"""A custom factor: a workspace plugin research computes like a built-in factor.

A factor plugin is one `plugin new` writes and `plugin verify` passes: it reads nothing but
its slice (READ_ONLY), which holds `dates` and `symbols` and its fields, and it answers `dates`
and `values`. The workspace's plugins.toml, read by name and fingerprint with no folder scan,
is the one reviewable listing of the custom factors it offers. A factor names one as its
formula reference, `factor.plugin.<name>`. Each of its fields is a projected source column:
`close` is the provider-adjusted close, `volume` the raw volume, and every other column by its
own name.

Its identity is its own closure. Its implementation hash is the plugin's fingerprint, so an
edit of the plugin moves only its own factor; enabling it moves the workspace's
installed-capability hash and no built-in factor's identity, since the built-in kernels and
the registry module their identities measure are untouched. Research runs it once per factor
per build, in its guarded child, over every listing's window in one Parquet slice. Each fault
is refused by name before any value is stored: a factor not enabled, a fingerprint that lapsed
(its closure no longer plugins.toml's, or no longer the one its plan was made with), an answer
whose sessions or length differ from its slice, and a value outside its output schema.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final
from uuid import UUID, uuid4

import numpy as np
import numpy.typing as npt

from alphalattice.capabilities.quant.factor_contracts import FactorSpec
from alphalattice.foundation.feature_engine.catalog.contracts import DesktopCoreFeatureBundle
from alphalattice.foundation.feature_engine.producers.base_materializer import _REQUIRED_COLUMNS
from alphalattice.foundation.feature_engine.producers.factors.catalog import (
    installed_feature_kernels,
)
from alphalattice.foundation.feature_engine.producers.factors.registry import (
    FeatureKernelRegistry,
    RegisteredFeatureKernel,
)
from alphalattice.protocols.plugin_contract import CatalogRead, EffectMode, ExecutionContext

if TYPE_CHECKING:
    import pandas as pd

    from alphalattice.control.product_host.plugins.registry import VerifiedPlugin

PREFIX: Final = "factor.plugin."
"""A custom factor's formula reference: this, then its plugin's name."""
SLICE_COLUMNS: Final = MappingProxyType(
    {
        "close": "provider_adjusted_close",
        "volume": "volume_raw",
        **{column: column for column in _REQUIRED_COLUMNS if column != "session_date"},
    }
)
"""Each field a factor plugin's slice may hold, and the projected source column it reads."""
_SLICE, _ANSWER = frozenset({"dates", "symbols"}), frozenset({"dates", "values"})


@dataclass(frozen=True, slots=True)
class CustomFactor:
    """One enabled factor plugin: its name, verified fingerprint and fields.

    Attributes:
        name: The plugin's name, its key in plugins.toml.
        fingerprint: Its verified closure's BLAKE3, its factor's implementation hash.
        fields: Each slice field with the source column it reads (None: no such column).
    """

    name: str
    fingerprint: str
    fields: tuple[tuple[str, str | None], ...]

    @property
    def required_fields(self) -> tuple[str, ...]:
        """The source columns it reads, sorted, as a factor's specification names them."""
        return tuple(sorted({column for _, column in self.fields if column is not None}))


class WorkspaceKernelRegistry(FeatureKernelRegistry):
    """The built-in kernels and the workspace's enabled custom factors.

    A built-in factor resolves, hashes and computes as before. A custom factor's
    implementation hash is its plugin's fingerprint; it is never computed one listing at a
    time, and its build runs it once (`custom_factor_values`).
    """

    def __init__(
        self,
        kernels: tuple[RegisteredFeatureKernel, ...],
        custom: Mapping[str, CustomFactor],
        refused: Mapping[str, str],
    ) -> None:
        """Index the built-in kernels and the custom factors by formula reference.

        Args:
            kernels: The installed built-in kernels.
            custom: Each enabled factor plugin by its formula reference.
            refused: Each enabled plugin the registry refused, by formula reference, with
                its refusal code.
        """
        super().__init__(kernels)
        self.custom = MappingProxyType(dict(custom))
        self.refused = MappingProxyType(dict(refused))

    def capability_payload(self) -> dict[str, object]:
        """The built-in kernels' payload, and each enabled custom factor by fingerprint; with
        none enabled, the built-in payload exactly, so its installed-capability hash is too."""
        payload = super().capability_payload()
        if not self.custom:
            return payload
        payload["custom_factors"] = [
            {
                "formula_ref": reference,
                "fingerprint": factor.fingerprint,
                "required_fields": list(factor.required_fields),
            }
            for reference, factor in sorted(self.custom.items())
        ]
        return payload

    def implementation_hash(
        self, specification: FactorSpec, *, core_bundle: DesktopCoreFeatureBundle
    ) -> str:
        """A custom factor's fingerprint; a built-in's identity as the built-in registry has it.

        Raises:
            ValueError: A custom factor's refusal (`custom_factor_of`), or a built-in's.
        """
        if not specification.formula_ref.startswith(PREFIX):
            return super().implementation_hash(specification, core_bundle=core_bundle)
        return self.custom_factor_of(specification).fingerprint

    def custom_factor_of(self, specification: FactorSpec) -> CustomFactor:
        """The enabled custom factor a specification names, its fields its own.

        Raises:
            ValueError: `feature_research.custom_factor_not_enabled:<name>`,
                `feature_research.custom_factor_fingerprint_lapsed:<name>`,
                `feature_research.custom_factor_refused:<name>:<code>` for another registry
                refusal, `feature_research.custom_factor_field_unknown:<name>:<field>`, or the
                built-in rule's refusal when its required fields differ from the plugin's.
        """
        reference = specification.formula_ref
        name = reference.removeprefix(PREFIX)
        if reference in self.refused:
            code = self.refused[reference]
            if code == "plugin_registry.closure_changed":
                raise ValueError(f"feature_research.custom_factor_fingerprint_lapsed:{name}")
            raise ValueError(f"feature_research.custom_factor_refused:{name}:{code}")
        factor = self.custom.get(reference)
        if factor is None:
            raise ValueError(f"feature_research.custom_factor_not_enabled:{name}")
        unknown = [field for field, column in factor.fields if column is None]
        if unknown:
            raise ValueError(f"feature_research.custom_factor_field_unknown:{name}:{unknown[0]}")
        if specification.required_fields != factor.required_fields:
            raise ValueError("Feature specification required fields differ from its kernel")
        return factor

    def compute(self, source: pd.DataFrame, specification: FactorSpec) -> pd.Series:
        """A built-in factor's values for one listing; a custom factor is refused here.

        Raises:
            ValueError: `feature_research.custom_factor_runs_once_per_build:<name>`.
        """
        if specification.formula_ref.startswith(PREFIX):
            name = specification.formula_ref.removeprefix(PREFIX)
            raise ValueError(f"feature_research.custom_factor_runs_once_per_build:{name}")
        return super().compute(source, specification)


def is_custom(specification: FactorSpec) -> bool:
    """Whether a factor's formula reference names a custom factor."""
    return specification.formula_ref.startswith(PREFIX)


def implementation_moved(specification: FactorSpec) -> str:
    """The refusal of a factor whose implementation is no longer its plan's: a custom factor's
    fingerprint lapsed, a built-in's plan is owed again."""
    if is_custom(specification):
        name = specification.formula_ref.removeprefix(PREFIX)
        return f"feature_research.custom_factor_fingerprint_lapsed:{name}"
    return "feature_research.implementation_changed_replan"


def workspace_kernel_registry(workspace: Path) -> WorkspaceKernelRegistry:
    """The kernels a workspace's research computes: the built-in ones and each factor plugin
    its plugins.toml enables (none without the file, and plugins.toml is never written here)."""
    custom: dict[str, CustomFactor] = {}
    refused: dict[str, str] = {}
    if (workspace / "plugins.toml").exists():
        from alphalattice.control.product_host.plugins.registry import (  # lazy: plugins enabled
            PluginRefused,
            PluginRegistry,
        )

        for name, closure in PluginRegistry(workspace).workspace_plugins().items():
            if isinstance(closure, PluginRefused):
                refused[PREFIX + name] = closure.code
            elif (factor := _factor(name, closure)) is not None:
                custom[PREFIX + name] = factor
    return WorkspaceKernelRegistry(installed_feature_kernels(), custom, refused)


def _factor(name: str, closure: VerifiedPlugin) -> CustomFactor | None:
    """The custom factor an enabled plugin is, or None for a plugin of another shape."""
    spec = closure.spec
    given = set(spec.input_schema.get("required", ()))
    answered = set(spec.output_schema.get("required", ()))
    if spec.effect_mode is not EffectMode.READ_ONLY or not (
        given >= _SLICE and answered >= _ANSWER
    ):
        return None
    fields = tuple(sorted((field, SLICE_COLUMNS.get(field)) for field in given - _SLICE))
    return CustomFactor(name, spec.code_role_hash, fields)


def _refusal(name: str, code: str) -> str:
    """A custom factor's refusal by name, from its plugin registry's."""
    return "feature_research." + {
        "plugin_registry.capability_unlisted": f"custom_factor_not_enabled:{name}",
        "plugin_registry.closure_changed": f"custom_factor_fingerprint_lapsed:{name}",
        "plugin_registry.confirmation_required": f"custom_factor_unconfirmed:{name}",
    }.get(code, f"custom_factor_refused:{name}:{code}")


def unconfirmed_custom_factor(
    workspace: Path, specifications: Iterable[FactorSpec], *, attended: bool
) -> tuple[str, UUID | None] | None:
    """Before a build is dispatched: the first custom factor it computes that may not record its
    values, by name, with the question an attended caller is asked; None when every one may.

    A custom factor's values are recorded as results, so its run needs a person's confirmation of
    its fingerprint whatever its effect mode declares; plugins.toml only enables it.
    """
    from alphalattice.control.product_host.plugins.registry import (  # lazy: a custom factor
        PluginRefused,
        PluginRegistry,
    )

    registry = None
    for specification in specifications:
        if not is_custom(specification):
            continue
        name = specification.formula_ref.removeprefix(PREFIX)
        registry = registry or PluginRegistry(workspace)
        try:
            registry.guarded(name, attended=attended, records_result=True)
        except PluginRefused as error:
            asked = error.decision.id if error.decision is not None else None
            return _refusal(name, error.code), asked
    return None


def custom_factor_values(
    workspace: Path,
    factor: CustomFactor,
    *,
    sessions: Sequence[date],
    listings: Sequence[str],
    columns: dict[str, npt.NDArray[np.float64]],
) -> npt.NDArray[np.float64]:
    """One run of a custom factor in its guarded child over every listing's window.

    Args:
        workspace: The workspace whose plugins.toml enables it.
        factor: The factor, as its plan's registry read it.
        sessions: The slice's sessions, oldest first.
        listings: The slice's listings, in the Panel's order.
        columns: Each source column it reads, one row per session and one value per listing;
            taken: emptied once its slice is written, so the slice decoded for its input check
            takes the arrays' place in the build's buffer budget.

    Returns:
        Its values, one row per session and one column per listing, NaN where it answered None.

    Raises:
        ValueError: `feature_research.custom_factor_not_enabled:<name>`,
            `feature_research.custom_factor_fingerprint_lapsed:<name>`,
            `feature_research.custom_factor_unconfirmed:<name>` until a person confirms its
            fingerprint for recording results,
            `feature_research.custom_factor_refused:<name>:<code>`,
            `feature_research.custom_factor_input_invalid:<name>` for a slice outside its input
            schema, `feature_research.custom_factor_output_invalid:<name>` for an answer outside
            its output schema, `feature_research.custom_factor_failed:<name>:<code>` for another
            refusal of its run, or `feature_research.custom_factor_misaligned:<name>` for an
            answer whose sessions or length differ from its slice.
    """
    from alphalattice.control.product_host.plugins.registry import (  # lazy: a custom factor
        PluginRefused,
        PluginRegistry,
    )
    from alphalattice.control.task_control.plugin_child import GuardedPlugin  # lazy: its run
    from alphalattice.control.task_control.plugin_staging import (  # lazy: its run
        OUTPUT,
        StagingRefused,
        check_plugin_slice,
        checked_plugin_output,
        read_slice_arrays,
        write_slice,
    )
    from alphalattice.control.task_control.scratch import task_scratch_directory  # lazy: its run

    name = factor.name
    try:
        verified = PluginRegistry(workspace).guarded(name, attended=False, records_result=True)
    except PluginRefused as error:
        raise ValueError(_refusal(name, error.code)) from error
    if verified.spec.code_role_hash != factor.fingerprint:
        raise ValueError(f"feature_research.custom_factor_fingerprint_lapsed:{name}")
    dates = [session.isoformat() for session in sessions]
    read = CatalogRead(
        snapshot_id="custom-factor", input_versions=dict.fromkeys(verified.spec.inputs, 0)
    )
    invocation = verified.spec.invoke({}, read)
    with tempfile.TemporaryDirectory(prefix="custom-factor-", dir=task_scratch_directory()) as run:
        staging, data = Path(run) / "staging", Path(run) / "data"
        staging.mkdir()
        data.mkdir()
        slice_path = staging / "slice.parquet"
        write_slice(
            slice_path,
            {"dates": dates, "symbols": list(listings)},
            {field: columns[column] for field, column in factor.fields if column},
        )
        columns.clear()  # the slice holds them now; its check decodes them again, no copy beside
        context = ExecutionContext(
            invocation_id=uuid4(),
            catalog_snapshot_id=invocation.catalog_snapshot_id,
            readonly_data_root=data,
            staging_dir=staging,
            lease=verified.spec.lease,
        )
        try:
            check_plugin_slice(
                read_slice_arrays(slice_path), verified.spec
            )  # as its child reads it
            GuardedPlugin(verified.entry, verified.sources, invocation, slice=slice_path)(context)
            answer: Any = checked_plugin_output(staging / OUTPUT, verified.spec)
        except StagingRefused as error:
            faults = {
                "task_control.plugin_input_invalid": f"custom_factor_input_invalid:{name}",
                "task_control.plugin_output_invalid": f"custom_factor_output_invalid:{name}",
            }
            if error.code in faults:
                raise ValueError("feature_research." + faults[error.code]) from error
            raise ValueError(
                f"feature_research.custom_factor_failed:{name}:{error.code}"
            ) from error
    values = answer.get("values")
    if (
        answer.get("dates") != dates
        or not isinstance(values, list)
        or len(values) != len(dates)
        or any(not isinstance(row, list) or len(row) != len(listings) for row in values)
    ):
        raise ValueError(f"feature_research.custom_factor_misaligned:{name}")
    return np.array(values, dtype=np.float64)  # None, a missing value, is NaN


__all__ = [
    "PREFIX",
    "SLICE_COLUMNS",
    "CustomFactor",
    "WorkspaceKernelRegistry",
    "custom_factor_values",
    "implementation_moved",
    "is_custom",
    "unconfirmed_custom_factor",
    "workspace_kernel_registry",
]
