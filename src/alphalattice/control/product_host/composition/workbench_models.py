"""The models a workspace has trained, for the Workbench's Models page: whether each still ranks the
returns that follow, month by month, and which running strategy it serves."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast
from uuid import UUID

import numpy as np

from alphalattice.control.product_host.composition.local_web_query import _optional
from alphalattice.control.product_host.composition.portfolio_result_context import (
    installed_authority,
)
from alphalattice.control.product_host.composition.strategy_calibration import RESULT_CATEGORY
from alphalattice.control.task_control.contracts import TaskLifecycle
from alphalattice.foundation.data_layer import history
from alphalattice.interface.local_application.strategy_page import model_name, strategy_name
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.investment.alpha_research.evaluation.metrics import HELD_NAMES
from alphalattice.investment.alpha_research.evaluation.record import (
    ScoredSessions,
    model_record,
    model_standing,
)
from alphalattice.investment.alpha_research.experiments.authoring import ALPHA_EXPERIMENT_KIND
from alphalattice.investment.alpha_research.publication.artifacts import AlphaCurrentArtifactStore
from alphalattice.investment.alpha_research.scores.model_renewal import (
    AlphaTrainingObservations,
    read_lifecycle_admission,
)
from alphalattice.investment.portfolio_strategy_lab.application.calibration import (
    PreparedPortfolioComponentInput,
    load_observations,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import LANES
from alphalattice.investment.portfolio_strategy_lab.publication.artifacts import (
    PortfolioResearchArtifactStore,
)
from alphalattice.kernel.identity import blake3_from_filename

if TYPE_CHECKING:
    import numpy.typing as npt

    from alphalattice.control.product_host.composition.portfolio_operations_core import (
        _PortfolioOperationsCore,
    )
    from alphalattice.control.product_host.composition.research_workspace import (
        ResearchWorkspaceManifest,
    )
    from alphalattice.interface.local_application.person_report import Language
    from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
        LifecyclePortfolioAuthority,
    )

_MEASURED: Final = {
    "ic": "ic_mean",
    "ic_t": "ic_t",
    "excess": "held_excess",
    "excess_t": "held_excess_t",
}
"""A figure of the page, and the measure a study's own run recorded it as."""


def read_workbench_models(
    operations: _PortfolioOperationsCore, query: Mapping[str, list[str]]
) -> dict[str, Any]:
    """The Models page's one read of what was trained here, those in use first.

    Args:
        operations: The Host's operations: its studies, its workspace and what runs forward.
        query: The request's query, which names the language of the names.

    Returns:
        Each trained model: its study, what it is, the days it was scored on, the running
        strategies it serves, its figures and where it stands by them. One in use is read from the
        strategy's own record, month by month and to its last settled day; another has what its
        study measured, each figure None where it recorded none.
    """
    if set(query) - {"language"}:
        raise LocalWebError("workbench.query_field_unknown")
    asked = _optional(query, "language")
    if asked not in {None, "en", "zh"}:
        raise LocalWebError("local_web.query_parameter_invalid:language")
    language: Language = "zh" if asked == "zh" else "en"
    measured = history.read_study_measures(tuple(_MEASURED.values()))
    used = _used(operations)
    registry = operations.workspace_session.task_control_registry
    rows = cast("list[dict[str, Any]]", operations.experiments.listing()["experiments"])
    models = []
    for row in rows:
        if (row["kind"], row["lifecycle"]) != (ALPHA_EXPERIMENT_KIND, TaskLifecycle.SUCCEEDED):
            continue
        task = str(row["task_id"])
        figures = measured.get(task, {})
        own = {name: figures.get(metric) for name, metric in _MEASURED.items()}
        models.append(
            {
                "task_id": task,
                "name": model_name(str(row.get("component_recipe_id")), language),
                "method": row.get("model_adapter_id"),
                "features": len(row.get("factor_ids") or ()),
                "made": registry.task(UUID(task)).admitted_at.isoformat(),
                "start": row["sessions"]["start"],
                "end": row["sessions"]["end"],
                "serves": [],
                "record": None,
                "standing": own["ic"] and model_standing((own["ic"], own["ic_t"])),
                **own,
                **used.get(task, {}),
            }
        )
    for model in models:
        model["serves"] = [strategy_name(package, language) for package in model["serves"]]
    models.sort(key=lambda m: (bool(m["serves"]), m["made"]), reverse=True)
    return {"status": "MODELS", "names": HELD_NAMES, "models": models}


def _used(operations: _PortfolioOperationsCore) -> dict[str, dict[str, Any]]:
    """What each model a running strategy was built from does for it, by the model's study."""
    manifest = operations.workspace_manifest
    if operations.activations is None:
        return {}
    own = {v.strategy_id: v.artifact for v in manifest.research_strategies or ()}
    workspace = operations.workspace_session.workspace
    found: dict[str, dict[str, Any]] = {}
    for package in operations.activations.running():
        hashes = {
            v.strategy_package_hash
            for v in manifest.decision_updates or ()
            if v.strategy_package_id == package
        }
        for artifact in (own[package],) if package in own else manifest.strategy_artifacts:
            expected = blake3_from_filename(Path(artifact.relative_path).stem)
            opened = installed_authority(workspace, manifest, expected)
            if opened is None:
                continue
            store, authority = PortfolioResearchArtifactStore(opened[0]), opened[1]
            for component in authority.components:
                later = _latest_input(store, hashes, component.component_recipe_hash)
                record = operations.readbacks.read(
                    ("model_record", component.receipt_hash, later and later.content_hash),
                    lambda c=component, a=authority, s=store, n=later: model_record(
                        _joined(s, a, c, n), *_trained(workspace, manifest, c.component_id)
                    ),
                )
                row = found.setdefault(str(component.task_id), {"serves": []})
                row["serves"].append(package)
                row.update({name: record[name] for name in ("standing", *_MEASURED)}, record=record)
    return found


def _joined(
    store: PortfolioResearchArtifactStore,
    authority: LifecyclePortfolioAuthority,
    component: Any,
    later: PreparedPortfolioComponentInput | None,
) -> ScoredSessions:
    """The installed strategy's record of a model, and after it each day its updates added."""
    names = authority.ordered_listing_ids
    ends = dict(zip(authority.formation_sessions, authority.holding_end_sessions, strict=True))

    def lane(identity: str, rows: int) -> npt.NDArray[np.float64]:
        packed = store.load_packed_bytes(category=LANES, content_hash=identity)
        return np.frombuffer(packed, dtype="<f8").reshape(rows, len(names))

    where = {day: row for row, day in enumerate(authority.formation_sessions)}
    kept = [(row, day) for row, day in enumerate(component.formation_sessions) if day in where]
    scored = [day for _, day in kept]  # the last scores wait for a return the record has not
    returns = lane(authority.returns_hash, len(where))[[where[day] for day in scored]]
    scores = lane(component.scores_hash, len(component.formation_sessions))
    first = ScoredSessions(
        tuple((day, ends[day]) for day in scored), scores[[row for row, _ in kept]], returns
    )
    if later is None or later.observation_hash is None:
        return first
    seen, latest, came, eligible = load_observations(store, later.observation_hash)
    new = [i for i, day in enumerate(seen.formation_sessions) if day > scored[-1]]
    axis = {name: i for i, name in enumerate(dict.fromkeys((*names, *seen.ordered_listing_ids)))}

    def widened(values: npt.NDArray[np.float64], held: Sequence[str]) -> npt.NDArray[np.float64]:
        wide = np.full((len(values), len(axis)), np.nan)
        wide[:, [axis[name] for name in held]] = values
        return wide

    added = np.where(eligible, latest, np.nan)[new]
    days = [(seen.formation_sessions[i], seen.holding_end_sessions[i]) for i in new]
    return ScoredSessions(
        (*first.sessions, *days),
        np.vstack([widened(first.scores, names), widened(added, seen.ordered_listing_ids)]),
        np.vstack([widened(returns, names), widened(came[new], seen.ordered_listing_ids)]),
    )


def _latest_input(
    store: PortfolioResearchArtifactStore, packages: set[str], recipe_hash: str
) -> PreparedPortfolioComponentInput | None:
    """What the strategy's last update prepared of a model; None before its first."""
    prepared = store.root / RESULT_CATEGORY
    if not prepared.is_dir():
        return None
    with os.scandir(prepared) as entries:
        files = [one for one in entries if one.name.endswith(".json")]
    for one in sorted(files, key=lambda one: -one.stat().st_mtime_ns):
        value = store.load(
            category=RESULT_CATEGORY,
            content_hash=blake3_from_filename(Path(one.name).stem) or "",
            model=PreparedPortfolioComponentInput,
            identity_field="content_hash",
        )
        if value.strategy_package_hash in packages and value.component_recipe_hash == recipe_hash:
            return value
    return None


def _trained(
    workspace: Path, manifest: ResearchWorkspaceManifest, component_id: str
) -> tuple[int, tuple[str, ...], bool]:
    """How many sessions ahead a model predicts, the months it is trained again in, and whether it
    ranks only the candidates chosen for it: from the admission its own labels were made under."""
    binding = next(v for v in manifest.score_inputs or () if v.component_id == component_id)
    admission = read_lifecycle_admission(
        workspace / binding.authority_relative_path, expected_hash=binding.authority_hash
    )
    store = AlphaCurrentArtifactStore(workspace / "artifacts")
    observed = store._load(
        "lifecycle-training-observations",
        admission.observations_hash,
        "content_hash",
        AlphaTrainingObservations,
    )
    sessions = store.load_frozen_observation_snapshot(observed.observation_hash).formation_sessions
    formed, known = next(
        (i, day) for i, day in enumerate(observed.label_available_sessions) if day is not None
    )
    # A return runs from the open after its session, and is known the session it ends.
    chosen = admission.component.candidate_semantics != "ALL_ELIGIBLE_FULL_UNIVERSE"
    return sessions.index(known) - formed - 1, admission.fit_vintages, chosen
