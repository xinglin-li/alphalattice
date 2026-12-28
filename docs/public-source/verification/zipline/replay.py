"""Replay one strategy scorecard offline and compare its daily book with Zipline."""

import argparse
import os
import subprocess
from pathlib import Path


def capture(data: Path, result: Path, output: Path) -> None:
    from capture_book import capture_book

    from alphalattice.control.product_host.composition import research_workspace, strategy_documents
    from alphalattice.control.product_host.composition.strategy_judge_task import tables_of
    from alphalattice.control.product_host.research_authoring.feature_activations import (
        feature_catalog_for,
    )
    from alphalattice.control.task_control.authored_file import kept
    from alphalattice.control.task_control.strategy_file import STRATEGY
    from alphalattice.control.workspace_runtime.paths import resolve_confined
    from alphalattice.foundation.data_layer import history
    from alphalattice.foundation.data_layer.history_file_results import judged
    from alphalattice.foundation.data_layer.history_file_tries import ended
    from alphalattice.foundation.feature_engine.runtime.strategy_days import lived_days
    from alphalattice.investment.portfolio_strategy_lab.application.strategy_trial import judge_try

    workspace = result.parents[2]
    manifest = research_workspace.read_research_workspace_manifest(workspace)
    if not manifest.data_root or Path(manifest.data_root).resolve() != data:
        raise ValueError("Bind the copied workspace to the copied data root before replaying.")
    digest = "blake3:" + result.stem.removeprefix("blake3-")
    held = strategy_documents.read(workspace, digest)
    catalog = feature_catalog_for(workspace, held["read_from"]["definitions"])
    if catalog is None:
        raise ValueError("The workspace does not hold the result's feature catalog.")

    known_us = held["read_from"]["known_us"]
    workspace_id = manifest.workspace_id
    try:
        log = history.held(data)
        matches = {
            trial.trial
            for trial in judged(log, workspace_id, "strategy")
            if trial.scorecard == digest
        }
        if len(matches) != 1:
            raise ValueError(
                f"{digest} must identify one completed strategy trial in workspace {workspace_id}; "
                f"found {len(matches)}."
            )
        (trial_id,) = matches
        trial = ended(log, workspace_id, trial_id)
        if trial.file != held["file"]:
            raise ValueError(
                "The scorecard's file differs from its completed trial's checked file."
            )
        strategy = kept(resolve_confined(workspace, STRATEGY.checked), trial.file, STRATEGY)
        history.open_history(
            workspace_id,
            workspace.name,
            workspace,
            data,
            can_export=lambda _loopback: False,
            defer_review_recovery=True,
        )
        folder = output / "answers"
        folder.mkdir()
        tables = tables_of(workspace, strategy, trial.tables)
        with capture_book() as observation:
            replay = judge_try(
                workspace,
                catalog,
                strategy,
                trial,
                folder,
                now_us=known_us,
                lived=lived_days(history.read_forward_record(known_us)),
                keep=strategy_documents.name_of,
                **tables,
            )
        observation.write(output / "market-bundle.json", held, replay)
    finally:
        history.close_history()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_root", type=Path, help="Copied data root")
    parser.add_argument("result", type=Path, help="Held scorecard in the copied workspace")
    parser.add_argument(
        "zipline_python", type=Path, help="Python from the isolated Zipline environment"
    )
    parser.add_argument(
        "output", type=Path, help="New directory for private input and aggregate report"
    )
    args = parser.parse_args()
    data, result, zipline = (
        p.resolve(strict=True) for p in (args.data_root, args.result, args.zipline_python)
    )
    output = args.output.resolve()
    output.mkdir(parents=True)
    os.environ.update(
        ALPHALATTICE_DATA_ROOT=str(data),
        ALPHALATTICE_CACHE_ROOT=str(output / "cache"),
        ALPHALATTICE_MODEL_STORE=str(output / "model-store"),
        ALPHALATTICE_BACKUP_ROOT=str(output / "backup"),
        ALPHALATTICE_NETWORK_DISABLED="1",
        ZIPLINE_ROOT=str(output / "zipline"),
    )
    capture(data, result, output)
    subprocess.run(
        [
            str(zipline),
            str(Path(__file__).with_name("compare_market_bundle.py")),
            str(output / "market-bundle.json"),
            str(result),
            str(output / "comparison.json"),
        ],
        check=True,
        timeout=900,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


if __name__ == "__main__":
    main()
