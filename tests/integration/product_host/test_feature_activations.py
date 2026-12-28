"""A workspace's daily catalog reads its activated formula factors (EX, part 3c-4)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from alphalattice.control.data_platform.maintenance.contracts import WorkspaceDataUpdateBinding
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    publish_research_workspace_manifest,
)
from alphalattice.control.product_host.maintenance import data_update
from alphalattice.control.product_host.maintenance.data_update import (
    installed_data_update_binding,
)
from alphalattice.control.product_host.research_authoring.feature_activations import (
    CATALOG_REVISIONS,
    FeatureActivation,
    FeatureExtensionRegistry,
    feature_catalog_for,
    workspace_feature_catalog,
)
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.producers.factors.formula import (
    formula_specification,
)
from alphalattice.kernel.identity import blake3_filename


def _activation(factor_id: str) -> FeatureActivation:
    shipped = FeatureCatalog.load()
    spec = formula_specification(
        shipped.factors[0].model_copy(
            update={
                "factor_id": factor_id,
                "formula_ref": "factor.formula",
                "formula": "-(close / lag(close, 5) - 1)",
                "lag_sessions": 0,
                "core_anchor": False,
            }
        )
    )
    return FeatureActivation(
        factor_id=factor_id,
        specification=spec,
        preprocessing_recipe="ROBUST_SECTOR_NEUTRAL_Z",
        feature_plan_hash="blake3:" + "a" * 64,
        trial_id="blake3:" + "b" * 64,
        methodology_hash="blake3:" + "c" * 64,
        packet_hash="blake3:" + "d" * 64,
        activated_at=datetime.now(UTC),
    )


@pytest.mark.proves("feature_engine.an_earlier_releases_catalog_resolves")
def test_a_workspace_catalog_is_the_shipped_one_with_its_activations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """requirement (EX): with nothing activated the workspace computes the shipped catalog; an
    activation joins its sorted axis and moves its hash, the data update binds it, and every
    catalog the workspace made resolves by its hash after a deactivation."""

    workspace = tmp_path / "workspace"
    shipped = FeatureCatalog.load()
    assert workspace_feature_catalog(workspace).binding == shipped.binding
    assert installed_data_update_binding(workspace) == installed_data_update_binding()

    FeatureExtensionRegistry(active=(_activation("formula_reversal_5"),)).write(workspace)
    activated = workspace_feature_catalog(workspace)
    assert activated.factor_ids == tuple(sorted((*shipped.factor_ids, "formula_reversal_5")))
    made = activated.binding.catalog_hash
    assert made != shipped.binding.catalog_hash
    prior = installed_data_update_binding(workspace)
    assert prior.feature_catalog_hash == made
    catalog_file = workspace / CATALOG_REVISIONS / f"{blake3_filename(made)}.json"
    assert catalog_file.is_file()

    FeatureExtensionRegistry().write(workspace)
    assert workspace_feature_catalog(workspace).binding == shipped.binding
    kept = feature_catalog_for(workspace, made)
    assert kept is not None and kept.factor_ids == activated.factor_ids
    assert feature_catalog_for(workspace, shipped.binding.catalog_hash) is not None
    # A Panel 0.2.15.2 built names the catalog it shipped, which states no method of its own.
    released = "blake3:64c0b626b004aa7c916868f225b29758a85c4867afa6bf37a272c79c6bb25ec1"
    earlier = feature_catalog_for(workspace, released)
    assert earlier is not None and earlier.adjusted_close_method is None
    assert shipped.adjusted_close_method == "dividend-adjusted-close.stored-close-and-actions"
    assert earlier.factor_ids == shipped.factor_ids and made != released
    assert shipped.binding.catalog_hash != released
    with pytest.raises(ValueError, match="payload shape is invalid"):
        FeatureCatalog.from_payload(shipped.to_payload() | {"adjusted_close_method": "another"})
    assert feature_catalog_for(workspace, "e" * 64) is None

    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / "market-data.duckdb").touch()
    panel = "blake3:" + "d" * 64
    ref = ArtifactResolver.feature_panel_manifest_uri(panel)
    profile = SimpleNamespace(
        market_profile_id=prior.market_profile_id,
        market="US",
        currency="USD",
        provider="yfinance",
        calendar_id="XNYS_XNAS",
        daily_price_basis="split_adjusted",
    )
    ready = SimpleNamespace(active_manifest_id="manifest", active_manifest_revision="revision")
    manifest = SimpleNamespace(profile=profile, revision_sha256=ready.active_manifest_revision)
    market = SimpleNamespace(
        database=SimpleNamespace(retain=lambda **_: nullcontext()),
        readiness=SimpleNamespace(load=lambda _: ready),
        load_universe_manifest=lambda _: manifest,
    )
    snapshot = {"snapshot_hash": panel, "catalog_hash": made, "manifest_uri": ref}
    panels = SimpleNamespace(feature_panel_snapshot_for_active=lambda _: snapshot)
    loads = []

    def archived_manifest(_resolver, handle):
        assert handle == ref
        loads.append(handle)
        if len(loads) == 2:
            raise LookupError("fixture archived Panel read")
        return {"safe_summary": {"lineage": {"catalog_hash": made}}}

    monkeypatch.setattr(ArtifactResolver, "load_feature_panel_manifest", archived_manifest)
    monkeypatch.setattr(data_update, "MarketDataRepository", lambda _: market)
    monkeypatch.setattr(data_update, "PanelStateRepository", lambda *_, **__: panels)
    with pytest.raises(LookupError, match="fixture archived Panel read"):
        data_update.read_archived_workspace_inputs(archive, workspace=workspace, panel_hash=panel)
    loads.clear()
    snapshot["snapshot_hash"] = "blake3:" + "e" * 64
    with pytest.raises(ValueError, match=r"^workspace_data_update\.panel_binding_mismatch$"):
        data_update.read_archived_workspace_inputs(archive, workspace=workspace, panel_hash=panel)
    loads.clear()
    snapshot["snapshot_hash"] = panel
    catalog_file.unlink()
    with pytest.raises(ValueError, match=r"^workspace_data_update\.panel_binding_mismatch$"):
        data_update.read_archived_workspace_inputs(archive, workspace=workspace, panel_hash=panel)


def test_a_feature_review_matches_the_executed_input_catalog_and_preprocessing(
    tmp_path: Path,
) -> None:
    """Control: Feature review matches executed input catalog and preprocessing."""

    from alphalattice.control.product_host.composition.feature_trials import FeatureTrial
    from alphalattice.control.product_host.research_authoring.feature_extensions import (
        FeatureExtensions,
    )
    from alphalattice.control.product_host.research_authoring.feature_research import (
        CATEGORY,
        ResearchFeatureDefinitions,
    )
    from alphalattice.foundation.feature_engine.catalog.research import (
        ResearchFeatureChange,
        plan_research_feature_change,
    )
    from alphalattice.foundation.feature_engine.catalog.service import FeatureCatalogCrudPlanner
    from alphalattice.foundation.feature_engine.producers.factors.catalog import (
        default_extension_kernel_registry,
    )
    from alphalattice.foundation.feature_engine.producers.factors.formula import formula_controls

    factor = "formula_reversal_5"
    spec = _activation(factor).specification
    catalog = FeatureCatalog.load()
    base = FeatureCatalogCrudPlanner(default_extension_kernel_registry()).revision(catalog)
    definitions = ResearchFeatureDefinitions(tmp_path)
    recipe = "ROBUST_SECTOR_NEUTRAL_Z"
    alternative = next(
        value for value in formula_controls()["preprocessing_recipes"] if value != recipe
    )

    def declare(
        *, reason="Original trial", preprocessing=recipe, binding="blake3:" + "a" * 64, joint=False
    ):
        edits = [
            {
                "operation": "CREATE",
                "factor_id": factor,
                "specification": spec.model_dump(mode="json"),
                "preprocessing_recipe": preprocessing,
            }
        ]
        if joint:
            other = _activation("formula_other").specification
            edits.append(
                {
                    "operation": "CREATE",
                    "factor_id": other.factor_id,
                    "specification": other.model_dump(mode="json"),
                    "preprocessing_recipe": recipe,
                }
            )
        request = ResearchFeatureChange.model_validate_json(
            json.dumps(
                {
                    "input_binding_hash": binding,
                    "base_revision_hash": base.revision_hash,
                    "edits": edits,
                    "reason": reason,
                }
            )
        )
        plan = plan_research_feature_change(
            catalog=catalog,
            base=base,
            source_panel_snapshot_hash="blake3:" + "b" * 64,
            request=request,
        )
        definitions.store.publish_json(
            category=CATEGORY, content_hash=plan.plan_hash, payload=plan.model_dump(mode="json")
        )
        return plan

    original = declare()
    identical = declare(reason="The same work described again")
    different = [
        declare(preprocessing=alternative),
        declare(binding="blake3:" + "c" * 64),
        declare(joint=True),
    ]
    assert identical.plan_hash != original.plan_hash
    trial = FeatureTrial(
        trial_id="blake3:" + "d" * 64,
        feature_plan_hash=original.plan_hash,
        baseline_task_id="baseline",
        baseline_alpha_task_id="baseline",
        caller="HUMAN",
        requested_at=datetime(2026, 10, 2, tzinfo=UTC),
        state="COMPLETED",
        outcome="COMPARED",
        feature_factor_ids=(factor,),
        steps={"FEATURE_BUILD": "build"},
    )

    class Builds:
        def definitions(self):
            return definitions

        def readback(self, task_id):
            assert str(task_id) == "00000000-0000-4000-8000-000000000001"
            return {
                "columns": [
                    {
                        "factor_id": factor,
                        "sessions": 10,
                        "listings": 2,
                        "cells": 20,
                        "available": 18,
                    }
                ]
            }

    trial.steps["FEATURE_BUILD"] = "00000000-0000-4000-8000-000000000001"

    class Trials:
        feature_builds = Builds()

        def records(self):
            return (trial,)

        def readback(self, trial_id):
            assert trial_id == trial.trial_id
            return {
                "comparison": {
                    "feature": {
                        "out_of_sample_evidence": [],
                        "correlation_with_present_factors": [],
                    },
                    "alpha_without_and_with": {
                        "standing": "COMPARED",
                        "change": {"mean_rank_ic": 0.125},
                    },
                }
            }

        def listing(self):
            return {"damaged": []}

    ledger = Trials()
    extensions = FeatureExtensions(tmp_path, lambda: trial.requested_at, trials=ledger, goals=None)
    for plan in (original, identical):
        packet = extensions.review(plan.plan_hash, factor)
        assert [row["feature_trial_id"] for row in packet["trials"]] == [trial.trial_id]
        assert packet["trials"][0]["alpha_change"] == {"mean_rank_ic": 0.125}
        assert packet["build"]["coverage"] == 0.9
        assert packet["next_requests"]["activate"]["feature_plan_hash"] == plan.plan_hash
    for plan in different:
        packet = extensions.review(plan.plan_hash, factor)
        assert packet["trials"] == [] and packet["build"] is None
        assert packet["standing"]["activation"] == "HELD"
        assert "activate" not in packet["next_requests"]
    listing = {
        row["feature_plan_hash"]: row
        for row in extensions.listing()["factors"]
        if row["factor_id"] == factor
    }
    assert listing[identical.plan_hash]["trial"]["feature_trial_id"] == trial.trial_id
    for plan in different:
        assert listing[plan.plan_hash]["trial"] is None
        assert "activate" not in listing[plan.plan_hash]["next_requests"]
    standing, unread = extensions.standing()
    (mine,) = [row for row in standing if row["factor_id"] == factor]
    assert mine["trial"]["feature_trial_id"] == trial.trial_id, "once, by the plan tried last"
    assert mine["next_requests"]["activate"]["feature_factor_id"] == factor
    assert unread == []


def test_feature_trial_keys_cover_every_executed_definition_field() -> None:
    """contract: generated field mutations cover the execution projection, not named recipes."""

    from alphalattice.control.product_host.research_authoring.feature_extensions import (
        FeatureExtensions,
    )
    from alphalattice.foundation.feature_engine.catalog.crud_contracts import (
        FeatureCatalogUpdatePlan,
    )
    from alphalattice.foundation.feature_engine.catalog.research import (
        research_feature_execution_spec,
    )

    class Work:
        def __init__(self, values):
            self.values = values

        def model_dump(self, *, mode, exclude):
            return {key: value for key, value in self.values.items() if key not in exclude}

    def plan(**changes):
        values = {
            "request": SimpleNamespace(input_binding_hash="input"),
            "source_panel_snapshot_hash": "panel",
            "candidate": SimpleNamespace(revision_hash="catalog"),
            "work": Work({name: name for name in FeatureCatalogUpdatePlan.model_fields}),
            "required_fields": ("close",),
            "preprocessing_recipes": {"formula": "recipe"},
        }
        return SimpleNamespace(**(values | changes))

    original = plan()
    key = FeatureExtensions._trial_key(original, "formula")
    assert FeatureExtensions._trial_key(plan(), "formula") == key
    for name in research_feature_execution_spec(original):
        if name == "input_binding_hash":
            changed = plan(request=SimpleNamespace(input_binding_hash="other"))
        elif name == "candidate_revision_hash":
            changed = plan(candidate=SimpleNamespace(revision_hash="other"))
        elif name == "work":
            for field in research_feature_execution_spec(original)["work"]:
                changed = plan(work=Work(original.work.values | {field: "other"}))
                assert FeatureExtensions._trial_key(changed, "formula") != key, field
            continue
        else:
            value = {"formula": "other"} if name == "preprocessing_recipes" else ("other",)
            changed = plan(**{name: value})
        assert FeatureExtensions._trial_key(changed, "formula") != key, name
    for name in ("threads", "workers", "batch", "cache"):
        assert FeatureExtensions._trial_key(plan(**{name: 2}), "formula") == key


def _definition_plans(work: Callable[[], object]) -> dict[str, SimpleNamespace]:
    def definition(recipe: str) -> SimpleNamespace:
        return SimpleNamespace(
            request=SimpleNamespace(input_binding_hash="blake3:" + "a" * 64),
            source_panel_snapshot_hash="blake3:" + "b" * 64,
            candidate=SimpleNamespace(revision_hash="blake3:" + "c" * 64),
            work=work(),
            required_fields=("close",),
            preprocessing_recipes={"formula": recipe},
        )

    return {
        "blake3:" + "1" * 64: definition("recipe-a"),
        "blake3:" + "2" * 64: definition("recipe-a"),
        "blake3:" + "3" * 64: definition("recipe-b"),
    }


def test_feature_build_reuses_execution_but_not_changed_source_axes(tmp_path: Path) -> None:
    """Control: Feature builds reuse execution but distinguish recipes and source axes."""

    from alphalattice.control.product_host.data_preparation.feature_research import (
        TASK_KIND,
        ResearchFeatureBuildApplication,
        implementation_hash,
    )
    from alphalattice.control.product_host.research_authoring.feature_materialization import (
        feature_source_projection_hash,
    )
    from alphalattice.control.task_control.contracts import TaskLifecycle
    from alphalattice.interface.local_application.dispatcher import CommandSubmission

    class Work:
        def model_dump(self, **kwargs):
            return {"base_compute_factor_ids": ["formula"], "panel_compute_factor_ids": ["formula"]}

    plans = _definition_plans(Work)
    payload = {
        "definition_plan_hash": "blake3:" + "1" * 64,
        "input_binding_hash": "blake3:" + "a" * 64,
        "sessions_hash": "blake3:" + "d" * 64,
        "listing_ids_hash": "blake3:" + "e" * 64,
        "implementation_hash": implementation_hash(preparation=True),
        "source_projection_hash": feature_source_projection_hash(),
        "caller": "HUMAN",
        "purpose": "PREPROCESS_VALUES",
    }

    class Registry:
        task = None

        def tasks(self):
            return () if self.task is None else (self.task,)

        def admit(self, *, input_envelope, goal, plan, observed_at):
            self.task = SimpleNamespace(
                task_kind=TASK_KIND,
                input=input_envelope,
                goal=goal,
                plan=plan,
                task_id=UUID("00000000-0000-4000-8000-000000000001"),
                lifecycle=TaskLifecycle.SUCCEEDED,
            )
            return SimpleNamespace(record=self.task)

    registry = Registry()

    class Owner(ResearchFeatureBuildApplication):
        def definitions(self, **kwargs):
            return SimpleNamespace(read=lambda name: plans[name])

        def readback(self, task_id):
            assert task_id == task.task_id
            if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
                return {"status": "RECOVERY_REQUIRED", "task_id": str(task_id)}
            return {"status": "BUILT", "columns": [{"available": 18}]}

    class Dispatcher:
        calls = 0

        def submit(self, command):
            self.calls += 1
            return CommandSubmission(TASK_KIND, "ADMITTED", owner.clock(), task.task_id, "QUEUED")

    owner = Owner(
        SimpleNamespace(
            workspace=tmp_path,
            task_control_registry=registry,
            mutation_gate=SimpleNamespace(hold=nullcontext),
        ),
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
    )
    owner.admit(payload)
    task = registry.task
    dispatcher = Dispatcher()
    for change in (
        {},
        {"definition_plan_hash": "blake3:" + "2" * 64, "caller": "EXTERNAL_AUTOMATION"},
        *({name: 2} for name in ("threads", "workers", "batch", "cache")),
    ):
        result = owner._submit(payload | change, dispatcher)
        assert result["status"] == "REUSED_EXACT" and result["columns"] == [{"available": 18}]
        assert (
            result["kernel_calls_this_request"] == result["preprocessing_calls_this_request"] == 0
        )
    assert dispatcher.calls == 0
    task.lifecycle = TaskLifecycle.RECOVERY_REQUIRED
    for held in (False, True):

        def resume(commands, *, only_task_id, held=held):
            assert tuple(commands) == (TASK_KIND,) and only_task_id == task.task_id
            return (task.task_id,) if held else ()

        answer = owner._submit(payload, SimpleNamespace(resume=resume))
        assert answer["task_id"] == str(task.task_id)
        assert answer["status"] == ("REUSED_IN_FLIGHT" if held else "RECOVERY_REQUIRED")
    task.lifecycle = TaskLifecycle.SUCCEEDED
    for name in ("input_binding_hash", "sessions_hash", "listing_ids_hash"):
        assert (
            owner._submit(payload | {name: "blake3:" + "9" * 64}, dispatcher)["status"]
            == "ADMITTED"
        )
    assert (
        owner._submit(payload | {"definition_plan_hash": "blake3:" + "3" * 64}, dispatcher)[
            "status"
        ]
        == "ADMITTED"
    )
    assert dispatcher.calls == 4


@pytest.mark.proves("feature_engine.an_older_workspace_keeps_its_method")
def test_an_older_workspace_keeps_the_catalog_it_was_made_with(tmp_path: Path) -> None:
    """requirement: what a workspace computes follows the catalog its manifest binds, so an earlier
    release's stays under that release's method with every factor a person activates in it."""

    def bind(workspace: Path, catalog_hash: str) -> WorkspaceDataUpdateBinding:
        held = installed_data_update_binding(None).model_dump(exclude={"content_hash", "kind"})
        binding = WorkspaceDataUpdateBinding.seal(**held | {"feature_catalog_hash": catalog_hash})
        publish_research_workspace_manifest(
            workspace,
            ResearchWorkspaceManifest.research_only("research-older").with_bindings(
                data_update=binding
            ),
        )
        return binding

    shipped, earlier = FeatureCatalog.load(), FeatureCatalog.earlier()
    for catalog in (shipped, earlier):  # both built and hashed once a process
        assert FeatureCatalog.shipped(catalog.binding.catalog_hash) is catalog
        assert catalog.shipped_base() is catalog
    older, new = tmp_path / "older", tmp_path / "new"
    bound = bind(older, earlier.binding.catalog_hash)
    assert workspace_feature_catalog(older) == earlier
    assert installed_data_update_binding(older) == bound  # nothing is owed at its next open
    assert workspace_feature_catalog(new) == shipped

    active: tuple[FeatureActivation, ...] = ()
    for name in ("formula_reversal_5", "formula_reversal_9"):
        active += (_activation(name),)
        for workspace in (older, new):
            FeatureExtensionRegistry(active=active).write(workspace)
        made = workspace_feature_catalog(older)
        assert made.reads_provider_series and name in made.factor_ids
        assert not workspace_feature_catalog(new).reads_provider_series
        bind(older, made.binding.catalog_hash)  # as the activation rebinds it
        assert workspace_feature_catalog(older) == made

    bind(new, "blake3:" + "c" * 64)
    assert not workspace_feature_catalog(new).reads_provider_series


def test_feature_trial_reopens_equivalent_declarations_on_one_baseline(tmp_path: Path) -> None:
    """Control: Equivalent feature trials reuse only the same recipe and baseline."""

    from alphalattice.control.product_host.composition.feature_trials import FeatureTrials

    class Work:
        def model_dump(self, **kwargs):
            return {"base_compute_factor_ids": ["formula"]}

    plans = _definition_plans(Work)
    baseline = UUID("00000000-0000-4000-8000-000000000001")

    class Ledger(FeatureTrials):
        def _baseline(self, task_id):
            return task_id, None

        def _plan(self, task_id):
            return SimpleNamespace(binding=SimpleNamespace(binding_hash="blake3:" + "a" * 64))

        def _advance(self, trial):
            # No calculation is installed in this synthetic ledger; a completed record's
            # state, timestamp and original declaration stay exactly as saved.
            assert trial.trial_id in {item.trial_id for item in self.records()}

        def readback(self, trial_id):
            return self._read(trial_id).model_dump(mode="json")

    ledger = Ledger(
        workspace=tmp_path,
        experiments=None,
        dispatcher=None,
        feature_builds=lambda: SimpleNamespace(
            definitions=lambda: SimpleNamespace(read=lambda h: plans[h])
        ),
        clock=lambda: datetime(2026, 10, 2, tzinfo=UTC),
    )
    original = ledger.start("blake3:" + "1" * 64, baseline, caller="HUMAN")
    assert ledger.start("blake3:" + "2" * 64, baseline, caller="EXTERNAL_AUTOMATION") == original
    assert len(ledger.records()) == 1
    assert (
        ledger.start("blake3:" + "3" * 64, baseline, caller="HUMAN")["trial_id"]
        != original["trial_id"]
    )
    another = UUID("00000000-0000-4000-8000-000000000002")
    assert (
        ledger.start("blake3:" + "1" * 64, another, caller="HUMAN")["trial_id"]
        != original["trial_id"]
    )
    assert len(ledger.records()) == 3
