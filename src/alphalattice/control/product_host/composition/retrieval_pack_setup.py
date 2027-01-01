"""Install, import or inspect the retrieval store's model packs.

    <retrieval python> scripts/install_retrieval_pack.py --status
    <retrieval python> scripts/install_retrieval_pack.py --install retrieval-store --network
    <retrieval python> scripts/install_retrieval_pack.py --import retrieval-store --from <pack-dir>

(`<retrieval python>` is `.venv-retrieval/Scripts/python.exe` on Windows and
`.venv-retrieval/bin/python` elsewhere.)

Packs live in the application model store (`--store`, else
`ALPHALATTICE_MODEL_STORE`, else the platform's application-data directory),
never in the Git checkout or a workspace: a store there, or one this process
cannot write, is refused by name, `--store <directory>` the way on, and every
other failure is answered in words too. `--install` fetches the pinned
revision's files from the Hub over HTTPS only with `--network` (an
explicitly admitted setup step; the product's `ALPHALATTICE_NETWORK_DISABLED`
stays as it is for everything else), printing the bytes as they arrive;
`--import` copies from a directory already holding the files. Every file is
verified against its pinned hash as it arrives and the pack is renamed into
place only when complete, so a cancelled or failed install is never an
installed pack -- and running the same `--install` again continues it where
it stopped (the files already staged, then the rest of a partial file). Nothing is uploaded,
no repository code runs, and installing changes no workspace: binding a
recipe into a workspace is `materialize_evidence_cro_authority.py --recipe`.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.capabilities.knowledge import model_store
from alphalattice.interface.local_application.cli_contract import join, shell, worded
from alphalattice.interface.local_application.failure_codes import setup_failure
from alphalattice.interface.local_application.read_views import emit_owner
from alphalattice.kernel.config import RootRefusedError, roots_explicit

PLAYPEN = resolve_playpen_root(Path(__file__))


def outside_checkout_and_workspaces(store: Path) -> Path:
    """The store, refused by name when it lies in the checkout or in a workspace.

    Packs stay outside both: the checkout is code, a workspace binds a pack by a link to the
    store. A store named by `--store` or `ALPHALATTICE_MODEL_STORE` keeps that boundary as the
    default one does.
    """
    from .research_workspace import RESEARCH_WORKSPACE_MANIFEST_NAME  # lazy: quick `--status`

    if store.is_relative_to(PLAYPEN):
        raise model_store.ModelStoreError("model_store.store_inside_checkout")
    if any((path / RESEARCH_WORKSPACE_MANIFEST_NAME).is_file() for path in (store, *store.parents)):
        raise model_store.ModelStoreError("model_store.store_inside_workspace")
    return store


_ELSEWHERE = (
    "Install into a directory this process can write, outside the checkout and any workspace, "
    'with `--store "<directory>"`, then give the Host and the Evidence setup that directory '
    "(ALPHALATTICE_MODEL_STORE, or the setup's `--model-store`)."
)
_AGAIN = "Every file already verified is kept, so the same command continues where it stopped."
_WORDS: dict[str, tuple[str, str]] = {
    "model_store.pointer_unreadable": (
        "The saved model-store pointer at {subject} could not be read or names an unavailable "
        "store. Repair that pointer or set ALPHALATTICE_MODEL_STORE to the intended store.",
        "REPAIR_THE_MODEL_STORE_POINTER",
    ),
    "model_store.pointer_unwritable": (
        "The pack is kept, but its model-store pointer at {subject} could not be written. "
        "Repair access to that path or set ALPHALATTICE_MODEL_STORE for the Host.",
        "REPAIR_THE_MODEL_STORE_POINTER",
    ),
    "model_store.store_unwritable": (
        "This process cannot create or write the model store, so no pack was installed. "
        + _ELSEWHERE,
        "INSTALL_INTO_A_WRITABLE_STORE",
    ),
    "model_store.store_inside_checkout": (
        "Model packs stay outside the checkout, and this store lies inside it, so no pack was "
        "installed. " + _ELSEWHERE,
        "INSTALL_INTO_A_STORE_OUTSIDE_THE_CHECKOUT_AND_WORKSPACES",
    ),
    "model_store.store_inside_workspace": (
        "Model packs stay outside every workspace, which binds a pack by a link to the store, and "
        "this store lies inside one, so no pack was installed. " + _ELSEWHERE,
        "INSTALL_INTO_A_STORE_OUTSIDE_THE_CHECKOUT_AND_WORKSPACES",
    ),
    "model_store.install_interrupted": (
        "The installation stopped on a file or connection error ({subject}). " + _AGAIN + " If it "
        "stops the same way, check the store's free space and the connection.",
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.download_refused": (
        "The Hub refused a pack file ({subject}), so the pack was not installed. " + _AGAIN,
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.file_identity_invalid": (
        "A pack file arrived with another hash than its pinned one ({subject}); it was removed "
        "and the pack was not installed. " + _AGAIN + " If it recurs, report the file.",
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.pack_incomplete": (
        "The staged pack does not hold exactly its pinned files ({subject}), so it was not "
        "installed. " + _AGAIN,
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.install_cancelled": (
        "The installation was cancelled before the pack was complete. " + _AGAIN,
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.install_in_progress": (
        "Another install is writing this pack now, so this one wrote nothing. Read the packs with "
        "`--status`; once that install has ended, the same command reuses what it published.",
        "RUN_THE_SAME_INSTALL_AGAIN",
    ),
    "model_store.import_source_missing": (
        "The directory `--from` names lacks a pack file ({subject}), so nothing was imported; "
        "import from a directory holding the pack's files, or install it with "
        "`--install <recipe> --network`.",
        "IMPORT_FROM_A_DIRECTORY_HOLDING_THE_PACK",
    ),
}
"""Each refusal the installer meets, in words with its way on: its own, since it never
reaches the Host."""


def pack_command(*arguments: str) -> list[str]:
    """This installer with these arguments, as the person runs it.

    The checkout's script, or the installed module.
    """
    if (PLAYPEN / "pyproject.toml").is_file():
        return [sys.executable, "scripts/install_retrieval_pack.py", *arguments]
    module = "alphalattice.control.product_host.composition.retrieval_pack_setup"
    return [sys.executable, "-m", module, *arguments]


def setup_guidance(code: str, *, store: Path | None = None) -> dict[str, object]:
    """The runtime fill or the model pack setup that an Evidence refusal needs."""
    if code in (
        "evidence_review.semantic_capability_not_ready",
        "evidence_review.retrieval_environment_not_loaded",
    ):
        from alphalattice.interface.local_application.retrieval_environment import (  # lazy: fill
            fill_command,
        )

        return {
            "next_commands": {
                "environment": join(fill_command(), shell()),
                "packs": join(pack_command("--status", "--view", "summary"), shell()),
            }
        }
    if code.partition(":")[0] != "model_store.pack_not_installed":
        return {}
    try:
        store = Path(store or model_store.default_store_root()).resolve()
    except RootRefusedError as error:  # no store to offer: the root to name instead
        return {"root": {"failure_code": error.failure_code, **error.fields()}}
    install = pack_command(
        "--install", model_store.RETRIEVAL_STORE, "--network", "--store", str(store)
    )
    return {
        "next_commands": {"packs": join(_status_command(store), shell())},
        "pack": {
            "store": str(store),
            "install": join(install, shell()),
            "before": "Run this command under the open first-use Goal's model download delegation "
            "or with the person's explicit consent. --network authorizes the pack download.",
        },
    }


def _status_command(store: Path) -> list[str]:
    """The installer's read-only check of this store, as the person runs it."""
    return pack_command("--status", "--view", "summary", "--store", str(store))


def _refused(code: str, store: Path | None, error: Exception) -> dict[str, object]:
    """Build a refusal with its words and way on, the store it names beside it, when one is."""
    base, _sep, subject = code.partition(":")
    detail, next_action = _WORDS.get(
        base,
        (
            "The installer refused with `{subject}`; nothing unverified was installed. If the "
            "same command refuses the same way again, report the code.",
            "RUN_THE_SAME_INSTALL_AGAIN",
        ),
    )
    refusal = {
        **setup_failure(error),
        "status": "REFUSED",
        "failure_code": code,
        "detail": detail.replace("{subject}", subject if base in _WORDS else code),
        "next_action": next_action,
        **_offer(store),
    }
    return refusal


def _offer(store: Path | None) -> dict[str, object]:
    """The store a refusal names and the read-only status of it it offers; none for no store."""
    if store is None:
        return {}
    return {"store": str(store), "next_commands": {"status": _status_command(store)}}


def _status(store: Path) -> dict[str, object]:
    return {
        "store": str(store),
        model_store.RETRIEVAL_STORE: {
            pack.pack_id: model_store.pack_status(store, pack).status
            for pack in model_store.RETRIEVAL_STORE_PACKS
        },
        "claim": "Pack presence and hashes; no retrieval quality is implied by a READY pack.",
    }


def _install(store: Path, recipe: str, *, network: bool, source: Path | None) -> dict[str, object]:
    if recipe != model_store.RETRIEVAL_STORE:
        raise SystemExit(f"unsupported recipe: {recipe}; {model_store.RETRIEVAL_STORE}")
    if source is None and not network:
        raise SystemExit("--install needs --network (an admitted download) or --from <directory>")
    results = {}
    encoder, reranker = model_store.RETRIEVAL_STORE_PACKS
    for pack in (encoder, reranker):
        if source is not None:
            # A pack directory as a workspace holds it: the encoder at the
            # root (the retained layout) or under `encoder/`, the reranker
            # under `reranker/`. A pack the directory does not hold is left
            # as it stands and reported.
            candidates = (source, source / "encoder") if pack is encoder else (source / "reranker",)
            found = next(
                (
                    c
                    for c in candidates
                    if model_store.verify_directory(c, pack, reuse_installed=False) is None
                ),
                None,
            )
            if found is None:
                results[pack.pack_id] = model_store.pack_status(store, pack).status
                continue
            fetch = model_store.local_directory_fetcher(found)
        else:
            fetch = model_store.hub_fetcher(received=_bytes_printer(pack.pack_id))

        def progress(name: str, index: int, total: int, pack_id: str = pack.pack_id) -> None:
            """Read the captured source document under its admitted contract."""
            print(f"{pack_id}: {index}/{total} {name}", flush=True)

        status = model_store.install_pack(store, pack, fetch, progress=progress)
        results[pack.pack_id] = status.status
    if model_store.PACK_INSTALLED in results.values():
        model_store.remember_store(store)
    return {"store": str(store), "recipe": recipe, "packs": results}


def _bytes_printer(pack_id: str) -> model_store.Received:
    """A line per file at about every 2% of it (and its last byte)."""
    shown: dict[str, int] = {}

    def received(name: str, done: int, total: int | None) -> None:
        """Read the captured source document under its admitted contract."""
        step = max((total or 0) // 50, 4 << 20)
        if done - shown.get(name, -step) >= step or done == total:
            shown[name] = done
            whole = f" of {total / 1e6:.1f}" if total else ""
            print(f"{pack_id}: {name} {done / 1e6:.1f}{whole} MB", flush=True)

    return received


def main(argv: list[str] | None = None) -> int:
    """Run the declared command and return its exit status."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--store", type=Path, help="The application model store (default: the platform's)."
    )
    parser.add_argument(
        "--status", action="store_true", help="The retrieval store's packs as they stand."
    )
    parser.add_argument(
        "--install",
        metavar="RECIPE",
        help="Fetch the retrieval store's packs at their pinned revisions.",
    )
    parser.add_argument(
        "--import",
        dest="import_recipe",
        metavar="RECIPE",
        help="Import the retrieval store's packs from --from.",
    )
    parser.add_argument(
        "--from", dest="source", type=Path, help="A directory holding a pack's files, for --import."
    )
    parser.add_argument(
        "--network", action="store_true", help="Admit the Hub download for --install."
    )
    parser.add_argument(
        "--view", choices=("compact", "full", "summary"), help=worded("cli.read.view")
    )
    parser.add_argument("--output", type=Path)
    parser.set_defaults(legacy_indent=1)
    arguments = parser.parse_args(argv)
    arguments.command_line = tuple(pack_command(*(sys.argv[1:] if argv is None else argv)))
    if (arguments.view or arguments.output) and (arguments.install or arguments.import_recipe):
        parser.error(str(worded("read.summary_only")).format(pointer="--status"))
    # Until a store is resolved, a refusal names the one the person gave, else the platform's;
    # with roots explicit, none: no refusal names or offers to read a default folder.
    store = arguments.store or (None if roots_explicit() else model_store._platform_store_root())
    try:
        store = (arguments.store or model_store.default_store_root()).resolve()
        if arguments.install:
            payload = _install(
                outside_checkout_and_workspaces(store),
                arguments.install,
                network=arguments.network,
                source=None,
            )
        elif arguments.import_recipe:
            if arguments.source is None:
                raise SystemExit("--import needs --from <directory>")
            payload = _install(
                outside_checkout_and_workspaces(store),
                arguments.import_recipe,
                network=False,
                source=arguments.source,
            )
        else:
            payload = _status(store)
    except RootRefusedError as error:
        # No store was resolved: the refusal names the variable, and its value when it has one.
        payload = {**setup_failure(error), "root": error.fields()}
    except model_store.ModelStoreError as error:
        payload = _refused(str(error), store, error)
    except OSError as error:
        # A file or connection error past the store's own checks: what was verified is kept.
        payload = _refused(f"model_store.install_interrupted:{type(error).__name__}", store, error)
    except Exception as error:
        arguments.legacy_indent = None
        payload = {**setup_failure(error), **_offer(store)}
    return emit_owner(arguments, payload)


if __name__ == "__main__":
    raise SystemExit(main())
