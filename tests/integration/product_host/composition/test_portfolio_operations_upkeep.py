"""A workspace's Host lets go of training sets as the Task that still needed them ends.

integration: the Task's record, the end of the reference and the sets' records are the product's
own, in a workspace a Host has open.
"""

from __future__ import annotations

import shutil
from datetime import date, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from alphalattice.capabilities.alpha_modeling.contracts import AlphaFitProvenanceReceipt
from alphalattice.control.product_host.composition.local_web_session import LocalPortfolioWebSession
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
)
from alphalattice.control.product_host.composition.task_kinds import (
    RESEARCH_EXPERIMENT_TASK_KIND,
    STRATEGY_SCORE_TASK_KIND,
)
from alphalattice.control.product_host.maintenance.data_update import bind_existing_data_workspace
from alphalattice.control.task_control.contracts import TaskLifecycle, TaskRecord
from alphalattice.control.task_control.registry import (
    DuckDbTaskControlRegistry,
    resolve_task_control_database,
)
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.data_layer import history
from alphalattice.investment.alpha_research.experiments.development_artifacts import (
    AlphaDevelopmentArtifactStore,
)
from alphalattice.investment.alpha_research.scores.frozen_inference import FrozenMarketScale
from alphalattice.investment.alpha_research.scores.heterogeneous_product import (
    INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    AlphaPreparedRefit,
    AlphaRenewedChild,
)
from alphalattice.investment.alpha_research.scores.product_lifecycle import (
    AlphaModelLifecycleRecipe,
    resolve_alpha_refit_plan,
)
from tests._support.identity_fixtures import fixture_digest
from tests.portfolio_strategy_lab.local_web_support import admit_market_fixture
from tests.workspace_maintenance.data_update_support import data_update_session
from tests.workspace_maintenance.local_data_provider import NOW
from tests.workspace_task_runner.task_control_support import compatibility, task_contract

TEST_SOURCE = "src/alphalattice/control/product_host/composition/portfolio_operations_upkeep.py"
COMPONENT = INSTALLED_HETEROGENEOUS_ALPHA_STRATEGY.component("G6_R0_FAST_REBOUND")


def _set_of(work: Path, vintage: str, *, sealed: bool = False) -> str:
    """A set the work prepared for one vintage, in its folder: its body, its record and, where it
    is `sealed`, each child of its fit."""
    source = fixture_digest("observations")
    plan = resolve_alpha_refit_plan(
        lifecycle=AlphaModelLifecycleRecipe.create(
            **{
                **AlphaModelLifecycleRecipe.from_component(COMPONENT).model_dump(
                    exclude={"content_hash"}
                ),
                "training_window_sessions": 20,
            }
        ),
        vintage=vintage,
        sessions=tuple(date(2025, 1, 1) + timedelta(days=i) for i in range(400)),
        component_recipe_hash=COMPONENT.recipe_hash,
        source_binding_hash=source,
        ordered_listing_ids=("a", "b"),
        ordered_feature_ids=COMPONENT.ordered_feature_ids,
    )
    store = AlphaDevelopmentArtifactStore(work)
    body = store._publish_packed_bytes(
        category="current/lifecycle-arrays",
        payload=f"{work.parent.name} {vintage}".encode(),
        use="training-set",
    )
    prepared = AlphaPreparedRefit.create(
        plan=plan,
        observations_hash=source,
        array_file_hash=body,
        training_binding_hash=fixture_digest("rows"),
        row_axis_hash=fixture_digest("axis"),
        row_count=1,
        market_scale=FrozenMarketScale(
            vintage=vintage,
            training_sessions=plan.training_sessions,
            source_binding_hash=source,
            center=(0.0, 0.0, 0.0),
            scale=(1.0, 1.0, 1.0),
        ),
    )
    store._publish("lifecycle-prepared-refits", prepared, "content_hash")
    for seed in plan.lifecycle.seeds if sealed else ():
        receipt = AlphaFitProvenanceReceipt.create(
            recipe_hash=COMPONENT.recipe_hash,
            training_binding_hash=prepared.training_binding_hash,
            estimator_content_hash=fixture_digest(f"estimator {seed}"),
            package_identity_hash=fixture_digest("package"),
            fit_call_count=1,
            predict_call_count=0,
        )
        store._publish("model-fit-provenance", receipt, "provenance_hash")
        child = AlphaRenewedChild.create(
            prepared_hash=prepared.content_hash,
            lifecycle_hash=plan.lifecycle.content_hash,
            vintage=vintage,
            seed=seed,
            operation_hash=fixture_digest(f"operation {seed}"),
            estimator_hash=receipt.estimator_content_hash,
            provenance_hash=receipt.provenance_hash,
            environment_hash=fixture_digest("environment"),
        )
        store._publish("lifecycle-model-children", child, "content_hash")
    return body


def _admitted(registry: DuckDbTaskControlRegistry, name: str, kind: str) -> TaskRecord:
    """A Task that may fit models, waiting: a study with its folder, or a score."""
    experiment = {"output_workspace": f"research-experiments/{name}"}
    envelope, goal, plan = task_contract(
        salt=name, kind=kind, study={"document": {"experiment": experiment}}
    )
    return registry.admit(input_envelope=envelope, goal=goal, plan=plan, observed_at=NOW).record


def _cancelled(registry: DuckDbTaskControlRegistry, task: TaskRecord) -> TaskLifecycle:
    """What the Task is once a person asked for its cancellation."""
    current = registry.task(task.task_id)
    done, _ = registry.request_cancel(
        task_id=task.task_id, expected_task_hash=current.record_hash, observed_at=NOW
    )
    return done.lifecycle


def _held(registry: DuckDbTaskControlRegistry, *sets: str) -> tuple[bool, ...]:
    return tuple(history.array_held_by(one, registry.workspace_id) for one in sets)


def _ends_written(registry: DuckDbTaskControlRegistry) -> int:
    log = history.holding()
    assert log is not None
    ((count,),) = log.read(
        "SELECT count(*) FROM event WHERE type = 'artifact.released' AND workspace_id = ?",
        (registry.workspace_id,),
    )
    return int(count)


def _bound(qualified: Path, workspace: Path) -> ResearchWorkspaceManifest:
    """A copy of the qualified workspace, bound and admitted, so its Host owes no upgrade."""
    shutil.copytree(qualified, workspace)
    manifest = bind_existing_data_workspace(workspace)
    admit_market_fixture(workspace, manifest.workspace_id)
    return manifest


@pytest.mark.proves("product_host.a_studys_training_sets_go_as_its_task_ends")
def test_a_studys_training_sets_go_in_the_unit_that_ends_its_task(
    qualified: Path, tmp_path: Path
) -> None:
    """Another study's end leaves the sets of one that still may run. The study's own end lets go
    of all but the newest, with the Task's last state; one whose record could not be read then
    stays held, stops nothing, and is let go once by the next Task that ends."""
    workspace = tmp_path / "workspace"
    service = data_update_session(workspace, _bound(qualified, workspace))
    service.start()
    registry = service.session.task_control_registry

    def ended(task: TaskRecord) -> None:
        assert _cancelled(registry, task) is TaskLifecycle.CANCELLED

    try:
        folder = workspace / "research-experiments" / "first" / "alpha-lifecycle"
        sets = [_set_of(folder, vintage) for vintage in ("2025-07", "2025-10")]

        def held() -> tuple[bool, ...]:
            return _held(registry, *sets)

        first, second, third = (
            _admitted(registry, name, RESEARCH_EXPERIMENT_TASK_KIND)
            for name in ("first", "second", "third")
        )
        ended(second)
        assert held() == (True, True)
        record = next(workspace.glob("research-experiments/first/**/lifecycle-prepared-refits/*"))
        kept = record.read_bytes()
        record.write_bytes(b"{" + kept)  # nobody can read it, as the first study ends
        ended(first)
        assert held() == (True, True)
        record.write_bytes(kept)
        ended(third)
        assert held() == (False, True)
        assert _ends_written(registry) == 1
    finally:
        service.stop()


@pytest.mark.proves("product_host.a_studys_training_sets_go_as_its_task_ends")
def test_a_score_still_owed_holds_the_strategies_sets(qualified: Path, tmp_path: Path) -> None:
    """A set of the strategies whose fit is sealed stays while the Task that asked for it may still
    publish its score, whichever other Task ends; that Task's own end lets go of it."""
    workspace = tmp_path / "workspace"
    service = data_update_session(workspace, _bound(qualified, workspace))
    service.start()
    registry = service.session.task_control_registry
    try:
        early = _set_of(workspace / "artifacts", "2025-07", sealed=True)
        late = _set_of(workspace / "artifacts", "2025-10")
        score = _admitted(registry, "score", STRATEGY_SCORE_TASK_KIND)
        study = _admitted(registry, "study", RESEARCH_EXPERIMENT_TASK_KIND)
        assert _cancelled(registry, study) is TaskLifecycle.CANCELLED
        assert _held(registry, early, late) == (True, True)
        assert _cancelled(registry, score) is TaskLifecycle.CANCELLED
        assert _held(registry, early, late) == (False, True)
        assert _ends_written(registry) == 1
    finally:
        service.stop()


@pytest.mark.proves("product_host.a_studys_training_sets_go_as_its_task_ends")
def test_a_study_whose_host_died_as_it_was_cancelled_lets_go_at_the_next_start(
    qualified: Path, tmp_path: Path
) -> None:
    """The cancellation stands and its writer has gone with the Host, so the next one ends the
    Task as it opens; its sets' references end then, once, and no later start writes them."""
    workspace = tmp_path / "workspace"
    manifest = _bound(qualified, workspace)

    def started() -> LocalPortfolioWebSession:
        service = data_update_session(workspace, manifest)
        service.start()
        return service

    service = started()
    try:
        registry = service.session.task_control_registry
        folder = workspace / "research-experiments" / "study" / "alpha-lifecycle"
        sets = [_set_of(folder, vintage) for vintage in ("2025-07", "2025-10")]
        study = _admitted(registry, "study", RESEARCH_EXPERIMENT_TASK_KIND)
        assert registry.start_next(
            compatibility=compatibility(study.plan), worker_instance_id=uuid4(), observed_at=NOW
        )
        assert _cancelled(registry, study) is TaskLifecycle.CANCEL_REQUESTED
        assert _ends_written(registry) == 0
        for _ in range(2):
            service.stop()
            service = started()
            registry = service.session.task_control_registry
            assert registry.task(study.task_id).lifecycle is TaskLifecycle.CANCELLED
            assert _held(registry, *sets) == (False, True)
            assert _ends_written(registry) == 1
    finally:
        service.stop()


@pytest.mark.proves("product_host.a_studys_training_sets_go_as_its_task_ends")
@pytest.mark.parametrize("way", ["cancelled", "ended for its successor", "replaced", "reconciled"])
def test_what_a_tasks_end_lets_go_is_written_whichever_way_it_ends(
    tmp_path: Path, way: str
) -> None:
    """Every end asks its owner once and writes the answer once. One its caller foresaw has it in
    its own unit, so an answer that fails leaves the Task as it was; any other, once it stands."""
    registry = DuckDbTaskControlRegistry(
        resolve_task_control_database(tmp_path), gate=WorkspaceMutationGate()
    )
    first, other = task_contract(salt="first"), task_contract(salt="other")
    task = registry.admit(
        input_envelope=first[0], goal=first[1], plan=first[2], observed_at=NOW
    ).record
    if way == "reconciled":
        task, _ = registry.start_next(
            compatibility=compatibility(first[2]), worker_instance_id=uuid4(), observed_at=NOW
        )
        task, _ = registry.request_cancel(
            task_id=task.task_id, expected_task_hash=task.record_hash, observed_at=NOW
        )
    asked: list[tuple[UUID, ...]] = []

    def write() -> None:
        raise OSError("the answer fails")

    registry.ending = lambda ids: (asked.append(tuple(ids)), write)[1]
    end = {
        "cancelled": lambda: registry.request_cancel(
            task_id=task.task_id, expected_task_hash=task.record_hash, observed_at=NOW
        ),
        "ended for its successor": lambda: registry.end_waiting(
            task, next_request=None, observed_at=NOW
        ),
        "replaced": lambda: registry.admit(
            input_envelope=other[0],
            goal=other[1],
            plan=other[2],
            observed_at=NOW,
            replaces=(task,),
        ),
        "reconciled": lambda: registry.reconcile_after_writer_acquisition(observed_at=NOW),
    }[way]
    with pytest.raises(OSError, match="the answer fails"):
        end()
    foreseen = way in ("cancelled", "ended for its successor")
    assert asked == [(task.task_id,)]
    assert registry.task(task.task_id).lifecycle is (
        TaskLifecycle.QUEUED if foreseen else TaskLifecycle.CANCELLED
    )
