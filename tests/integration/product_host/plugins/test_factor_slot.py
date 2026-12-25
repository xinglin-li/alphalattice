"""A custom factor: an enabled workspace plugin that research computes in its guarded child."""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest

from alphalattice.capabilities.quant.factor_contracts import FactorSpec
from alphalattice.control.product_host.plugins.authoring import new_plugin
from alphalattice.control.product_host.plugins.factor_slot import (
    custom_factor_values,
    unconfirmed_custom_factor,
    workspace_kernel_registry,
)
from alphalattice.control.product_host.plugins.registry import workspace_plugin
from alphalattice.control.task_control.plugin_child import GuardedPlugin
from alphalattice.control.task_control.plugin_guard import read_slice
from alphalattice.control.task_control.plugin_staging import read_slice_arrays
from alphalattice.control.task_control.scratch import own_task_scratch, task_scratch_directory
from alphalattice.foundation.feature_engine.catalog.contracts import desktop_core_feature_bundle
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    default_extension_kernel_registry,
    extension_factor_specs,
    installed_formula_specs,
)
from alphalattice.kernel.door import DECISIONS_DATABASE, Decisions

TEST_SOURCE = "src/alphalattice/control/product_host/plugins/factor_slot.py"
FIELDS = ("provider_adjusted_close", "volume_raw")
SESSIONS = tuple(date(2024, 1, 2) + timedelta(days=day) for day in range(8))
LISTINGS = ("AAA", "BBB", "CCC")
CLOSE = np.array(
    [[10.0 + row + column for column in range(3)] for row in range(8)], dtype=np.float64
)
CLOSE[3, 1] = np.nan  # a session one listing did not trade
COLUMNS = {"provider_adjusted_close": CLOSE, "volume_raw": np.full((8, 3), 1000.0)}


def _answer(change: str) -> Callable[[Path], None]:
    """A change to the template's run(), made just before its answer."""

    def changed(folder: Path) -> None:
        entry = folder / "my_factor.py"
        text = entry.read_text(encoding="utf-8")
        entry.write_text(text.replace("    return {", f"    {change}\n    return {{"), "utf-8")

    return changed


def _numbers_only(folder: Path) -> None:
    """The manifest's input cells narrowed to numbers, so a missing close is outside it."""
    manifest = folder / "plugin.json"
    declared = json.loads(manifest.read_text(encoding="utf-8"))
    declared["input_schema"]["properties"]["close"]["items"]["items"] = {"type": "number"}
    manifest.write_text(json.dumps(declared, indent=2), encoding="utf-8")


def _touch(folder: Path) -> None:
    """No change to the plugin."""


# Each fault: how its plugin changes before it is enabled (None: never enabled), whether a
# person confirmed it, and the refusal by name.
FAULTS = {
    "not-enabled": (None, False, "feature_research.custom_factor_not_enabled:my-factor"),
    "unconfirmed": (_touch, False, "feature_research.custom_factor_unconfirmed:my-factor"),
    "lapsed": (_touch, True, "feature_research.custom_factor_fingerprint_lapsed:my-factor"),
    "input-outside-schema": (
        _numbers_only,
        True,
        "feature_research.custom_factor_input_invalid:my-factor",
    ),
    "misaligned": (
        _answer("values = values[:-1]"),
        True,
        "feature_research.custom_factor_misaligned:my-factor",
    ),
    "outside-schema": (
        _answer("values[1][0] = 'up'"),
        True,
        "feature_research.custom_factor_output_invalid:my-factor",
    ),
}


def _enable(workspace: Path, change: Callable[[Path], None] = _touch) -> str:
    """Write the template, change it, and enable it by fingerprint."""
    from alphalattice.control.product_host.composition.research_workspace import (
        initialize_research_workspace,
    )

    initialize_research_workspace(workspace)
    new_plugin(workspace, "my-factor")
    change(workspace / "plugins" / "my-factor")
    fingerprint: str = workspace_plugin(workspace, "my-factor").spec.code_role_hash
    (workspace / "plugins.toml").write_text(
        f'[enabled]\n"my-factor" = "{fingerprint}"\n', encoding="utf-8"
    )
    return fingerprint


def _confirm(workspace: Path) -> None:
    """An attended build asks the person, who confirms the fingerprint for recording results."""
    asked = unconfirmed_custom_factor(workspace, [_spec()], attended=True)
    assert asked is not None and asked[1] is not None
    assert asked[0] == "feature_research.custom_factor_unconfirmed:my-factor"
    question = asked[1]
    Decisions(workspace / DECISIONS_DATABASE, lambda: question.id).answer(
        question, "approve", by_person=True
    )
    assert unconfirmed_custom_factor(workspace, [_spec()], attended=False) is None


def _spec() -> FactorSpec:
    """A research factor whose formula reference names the custom factor."""
    return FactorSpec.model_validate_json(
        json.dumps(
            {
                **extension_factor_specs()[0].model_dump(mode="json"),
                "factor_id": "my_factor_return",
                "formula_ref": "factor.plugin.my-factor",
                "formula": "close[t] / close[t-1] - 1",
                "required_fields": list(FIELDS),
                "minimum_observations": 1,
            }
        )
    )


@pytest.mark.proves("product_host.custom_factor_refuses_each_fault_by_name")
@pytest.mark.parametrize("fault", list(FAULTS), ids=list(FAULTS))
def test_each_custom_factor_fault_is_refused_by_name_before_a_value(
    tmp_path: Path, fault: str
) -> None:
    """Each fault is refused by name before a value is returned."""
    change, confirmed, code = FAULTS[fault]
    if change is not None:
        _enable(tmp_path, change)
    if confirmed:
        _confirm(tmp_path)
    if fault == "lapsed":
        entry = tmp_path / "plugins" / "my-factor" / "my_factor.py"
        entry.write_text(entry.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")

    def values() -> object:
        factor = workspace_kernel_registry(tmp_path).custom_factor_of(_spec())
        return custom_factor_values(
            tmp_path, factor, sessions=SESSIONS, listings=LISTINGS, columns=dict(COLUMNS)
        )

    with pytest.raises(ValueError, match=code) as refused:
        values()
    # a folder another program holds open is said in a note beside the refusal, never in its place
    assert str(refused.value) == code


@pytest.mark.proves("product_host.custom_factor_refuses_each_fault_by_name")
def test_a_held_temporary_folder_is_a_note_on_the_refusal_and_goes_with_its_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """regression (the public Verify, 2026-12-15): a slice another program held kept its folder
    from being removed, and that error replaced the factor's own refusal."""
    change, _confirmed, code = FAULTS["input-outside-schema"]
    _enable(tmp_path, change)
    _confirm(tmp_path)
    factor = workspace_kernel_registry(tmp_path).custom_factor_of(_spec())

    def held(folder: str, **_options: object) -> None:
        raise PermissionError(13, "held by another program", folder)

    with own_task_scratch(tmp_path, uuid4(), str(uuid4())):
        scratch = task_scratch_directory()
        assert scratch is not None
        with monkeypatch.context() as program:
            program.setattr(shutil, "rmtree", held)
            with pytest.raises(ValueError, match=code) as refused:
                custom_factor_values(
                    tmp_path, factor, sessions=SESSIONS, listings=LISTINGS, columns=dict(COLUMNS)
                )
        (left,) = scratch.glob("custom-factor-*")
        assert str(refused.value) == code
        assert [str(left) in note for note in refused.value.__notes__] == [True]
    assert not scratch.exists()


@pytest.mark.proves("product_host.custom_factor_moves_no_built_in_identity")
def test_enabling_a_custom_factor_moves_the_installed_hash_and_no_built_in_identity(
    tmp_path: Path,
) -> None:
    """Enabled, a custom factor's identity is its fingerprint and the installed-capability hash
    moves; every built-in factor's implementation hash stays, and without it nothing moves."""
    core = desktop_core_feature_bundle()
    shipped = default_extension_kernel_registry()
    plain = workspace_kernel_registry(tmp_path)
    fingerprint = _enable(tmp_path)
    enabled = workspace_kernel_registry(tmp_path)

    def hashes(registry: Any) -> list[str]:
        return [
            registry.implementation_hash(spec, core_bundle=core)
            for spec in installed_formula_specs()
        ]

    assert plain.installed_capability_hash == shipped.installed_capability_hash
    assert enabled.installed_capability_hash != shipped.installed_capability_hash
    assert hashes(plain) == hashes(enabled) == hashes(shipped)
    assert enabled.implementation_hash(_spec(), core_bundle=core) == fingerprint
    with pytest.raises(ValueError, match=r"custom_factor_runs_once_per_build:my-factor$"):
        enabled.compute(pd.DataFrame(), _spec())


@pytest.mark.proves("product_host.custom_factor_runs_once_in_its_guarded_child_as_its_kernel")
@pytest.mark.parametrize("input_seed", ["development"], indirect=True)
def test_research_builds_a_custom_factor_once_over_the_development_input(
    inputs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A confirmed plugin's build runs it once over every listing in its guarded child and
    stores, under its fingerprint, what the same run() answers in process, missing closes
    included."""
    from alphalattice.control.product_host.composition.research_workspace import (
        read_research_workspace_manifest,
    )
    from alphalattice.control.product_host.data_preparation.feature_research import (
        implementation_hash,
    )
    from alphalattice.control.product_host.research_authoring.feature_materialization import (
        feature_source_projection_hash,
        materialize_feature_columns,
    )
    from alphalattice.control.product_host.research_authoring.feature_research import (
        ResearchFeatureDefinitions,
    )
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.feature_engine.catalog.research_values import (
        ResearchFormulaValues,
    )
    from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
        PanelClosureArtifactStore,
    )

    fingerprint = _enable(inputs)
    given: list[dict[str, Any]] = []
    checked: list[dict[str, Any]] = []
    run = GuardedPlugin.__call__

    def counted(self: GuardedPlugin, context: Any, started: Any = None) -> Any:
        assert self.slice is not None
        given.append(read_slice(str(self.slice)))
        checked.append(read_slice_arrays(self.slice))
        return run(self, context, started)

    monkeypatch.setattr(GuardedPlugin, "__call__", counted)
    binding = read_research_workspace_manifest(inputs).experiment_inputs[0].binding_hash
    definitions = ResearchFeatureDefinitions(inputs)
    controls = definitions.controls(binding)
    spec = _spec()
    edit = {"operation": "CREATE", "factor_id": spec.factor_id, "specification": spec}
    plan = definitions.plan(
        {
            **controls["template"],
            "edits": [{**edit, "specification": spec.model_dump(mode="json")}],
            "reason": "a custom factor",
        }
    )

    from alphalattice.control.product_host.composition import feature_operations
    from alphalattice.control.product_host.composition.operation_route_families import (
        WorkspaceOperationCall,
    )
    from alphalattice.interface.local_application.portfolio_research import (
        PortfolioResearchOperationRequest,
    )

    owner: Any = SimpleNamespace(
        workspace_session=SimpleNamespace(workspace=inputs),
        feature_builds=SimpleNamespace(definitions=lambda: definitions),
    )
    refused = feature_operations.execute(
        WorkspaceOperationCall(
            owner,
            PortfolioResearchOperationRequest(
                operation="FEATURE_CATALOG_BUILD", feature_plan_hash=plan.plan_hash
            ),
            "HUMAN",
        )
    )
    assert refused is not None and refused["status"] == "REFUSED", refused
    assert refused["failure_code"] == "feature_research.custom_factor_unconfirmed:my-factor"
    assert refused["task_id"] is None and fingerprint in refused["detail"]
    approval = refused["next_requests"]["approve"]
    assert approval["decision_id"] == refused["decision_id"]
    [question] = Decisions(
        inputs / DECISIONS_DATABASE, lambda: pytest.fail("no new decision")
    ).pending_plugin_activations()
    assert str(question.id) == approval["decision_id"]
    _confirm(inputs)

    receipt = materialize_feature_columns(
        definitions=definitions,
        plan=plan,
        implementation_hash=implementation_hash(),
        source_projection_hash=feature_source_projection_hash(),
    )

    [entry] = [v for v in plan.candidate.features if v.factor_id == spec.factor_id]
    store = PanelClosureArtifactStore(ArtifactResolver(inputs / "artifacts"))
    column, stored = ResearchFormulaValues(store).open(dict(receipt.columns)[spec.factor_id])
    entry_path = inputs / "plugins" / "my-factor" / "my_factor.py"
    module_spec = importlib.util.spec_from_file_location("my_factor", entry_path)
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    [slice_] = given
    expected = np.array(module.run(slice_, None)["values"], dtype=np.float64)
    close = np.array(slice_["close"], dtype=np.float64)  # None, a session not traded, is NaN
    assert [v["formula_ref"] for v in controls["custom_factors"]] == [spec.formula_ref]
    assert entry.implementation_hash == column.implementation_hash == fingerprint
    assert receipt.computed_factor_ids == (spec.factor_id,)
    assert receipt.kernel_calls_in_this_attempt == 1
    assert slice_["symbols"] == list(column.listing_ids) and len(slice_["dates"]) > 250
    np.testing.assert_array_equal(stored, expected)
    assert np.isfinite(stored).sum() > 0.9 * stored.size
    assert np.isnan(close).any() and np.isnan(stored[np.isnan(close)]).all()
    [decoded] = checked  # the Host's check reads the same slice as arrays, with no Python rows
    assert isinstance(decoded["close"], np.ndarray) and decoded["symbols"] == slice_["symbols"]
    np.testing.assert_array_equal(decoded["close"], close)
    assert np.isnan(stored[0]).all()
