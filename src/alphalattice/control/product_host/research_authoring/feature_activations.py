"""The formula factors a person activated and the daily Feature catalog they make (EX).

The workspace's registry, `runtime/extensions/features.json`, holds each activation; the daily
catalog this workspace computes is the shipped one with its activations appended
(`workspace_feature_catalog`), which its data update composes and binds. Each catalog an
activation or a deactivation makes is kept by its hash (`runtime/extensions/feature-catalogs`), so
a Panel built under it resolves its definition later (`feature_catalog_for`); a catalog change
recomputes the daily Panel at the next data update. The review and a person's acts are
`feature_extensions`'.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from alphalattice.capabilities.domain_contracts.persistence import replace_with_retry
from alphalattice.capabilities.domain_contracts.project_layout import (
    read_research_workspace_document,
)
from alphalattice.capabilities.quant.factor_contracts import FactorSpec
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.kernel.identity import (
    BLAKE3_PATTERN,
    blake3_filename,
    is_blake3,
    read_sealed,
    record_sealed,
)
from alphalattice.markets import Market

REGISTRY = Path("runtime") / "extensions" / "features.json"
CATALOG_REVISIONS = Path("runtime") / "extensions" / "feature-catalogs"


class _Contract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class FeatureActivation(_Contract):
    """A person's activation of one formula factor into this workspace's daily catalog."""

    factor_id: str
    specification: FactorSpec
    preprocessing_recipe: str
    feature_plan_hash: str = Field(pattern=BLAKE3_PATTERN)
    trial_id: str = Field(pattern=BLAKE3_PATTERN)
    methodology_hash: str = Field(pattern=BLAKE3_PATTERN)
    packet_hash: str = Field(pattern=BLAKE3_PATTERN)
    """The review packet the person read, by content."""
    activated_by: Literal["HUMAN"] = "HUMAN"
    activated_at: datetime


class FeatureExtensionRegistry(_Contract):
    """The formula factors a workspace's daily catalog holds beyond the shipped ones."""

    active: tuple[FeatureActivation, ...] = ()

    @classmethod
    def read(cls, workspace: Path) -> Self:
        """The workspace's registry; empty when it holds none.

        Args:
            workspace: The workspace.

        Returns:
            The registry.
        """
        path = workspace / REGISTRY
        if not path.is_file():
            return cls()
        registry: Self = cls.model_validate_json(path.read_text(encoding="utf-8"))
        return registry

    def write(self, workspace: Path) -> None:
        """Replace the workspace's registry atomically, and keep the catalog it makes.

        Args:
            workspace: The workspace.
        """
        path = workspace / REGISTRY
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_suffix(".json.tmp")
        staged.write_text(
            json.dumps(self.model_dump(mode="json"), indent=1, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        replace_with_retry(staged, path)
        _keep(workspace, workspace_feature_catalog(workspace))


def activated_feature_specs(workspace: Path) -> tuple[FactorSpec, ...]:
    """The formula factors a person activated in this workspace, in activation order.

    Args:
        workspace: The Host's workspace.

    Returns:
        Their specs.
    """
    return tuple(value.specification for value in FeatureExtensionRegistry.read(workspace).active)


def workspace_feature_catalog(
    workspace: Path | None, *, of: Market | None = None
) -> FeatureCatalog:
    """The daily Feature catalog this workspace computes: the shipped one it was made with, and its
    activations.

    Args:
        workspace: The workspace; none reads the installed catalog.

    Returns:
        The catalog; the shipped one itself while nothing is activated.
    """
    shipped = _made_with(workspace)
    specs = () if workspace is None else activated_feature_specs(workspace)
    if not specs:
        return shipped if of is None else _market_catalog(shipped, of)
    payload = shipped.to_payload()
    # The catalog's axis is its factors sorted by id; an activation takes its place in it.
    payload["factors"] = sorted(
        [*payload["factors"], *(json.loads(spec.model_dump_json()) for spec in specs)],
        key=lambda value: str(value["factor_id"]),
    )
    catalog = FeatureCatalog.from_payload(payload)
    return catalog if of is None else _market_catalog(catalog, of)


def _market_catalog(catalog: FeatureCatalog, venue: Market) -> FeatureCatalog:
    """Select the price and volume formulas whose declared inputs the named market holds."""
    payload = catalog.to_payload()
    allowed = frozenset(
        {
            "provider_adjusted_close",
            "open_split_adjusted",
            "high_split_adjusted",
            "low_split_adjusted",
            "close_split_adjusted",
            "volume_raw",
        }
    )
    ids = {
        factor.factor_id
        for factor in catalog.non_market_dependent
        if set(factor.required_fields) <= allowed
    }
    payload["stable_id"] = f"{payload['stable_id']}-{venue.id.lower()}"
    payload["factors"] = [spec for spec in payload["factors"] if spec["factor_id"] in ids]
    policy = payload["maintenance_policy"]
    for key in (
        "market_dependent_factor_ids",
        "finite_calendar_factor_ids",
        "window_local_cumulative_factor_ids",
    ):
        policy[key] = [factor for factor in policy[key] if factor in ids]
    policy["market_reference"] = venue.reference
    policy["maximum_invalidation_overrides"] = {
        factor: bound
        for factor, bound in policy["maximum_invalidation_overrides"].items()
        if factor in ids
    }
    return FeatureCatalog.from_payload(payload)


def keep_feature_catalog(workspace: Path, catalog: FeatureCatalog) -> None:
    """Keep the prepared catalog where the saved Panel's readers find its exact revision."""
    _keep(workspace, catalog)


def _made_with(workspace: Path | None) -> FeatureCatalog:
    """The shipped catalog a workspace extends: the earlier releases' where its manifest binds one
    that reads the provider's series, else the installed one."""
    if workspace is not None:
        try:
            bound = read_research_workspace_document(workspace).get("data_update")
        except (FileNotFoundError, NotADirectoryError):
            bound = None  # no workspace yet: a first use makes it under the installed catalog
        if bound is not None:
            recorded = str(bound["feature_catalog_hash"])
            if (shipped := FeatureCatalog.shipped(recorded)) is not None:
                return shipped
            if (kept := _kept(workspace, recorded)) is not None:
                return kept.shipped_base()
    return FeatureCatalog.load()


def feature_catalog_for(workspace: Path, catalog_hash: str) -> FeatureCatalog | None:
    """The catalog a Panel recorded, by its hash: the shipped one, the one earlier releases
    shipped, or one this workspace kept.

    Args:
        workspace: The workspace.
        catalog_hash: The catalog hash the Panel's lineage names.

    Returns:
        The catalog, or None when no shipped or kept catalog has the hash.
    """
    return FeatureCatalog.shipped(catalog_hash) or _kept(workspace, catalog_hash)


def _kept(workspace: Path, catalog_hash: str) -> FeatureCatalog | None:
    """The catalog with this hash that the workspace kept for its activations, if any."""
    if not is_blake3(catalog_hash):
        return None
    path = workspace / CATALOG_REVISIONS / f"{blake3_filename(catalog_hash)}.json"
    if not path.is_file():
        return None
    return read_sealed(
        path,
        catalog_hash,
        lambda data: FeatureCatalog.from_payload(json.loads(data)),
        lambda kept: kept.binding.catalog_hash == catalog_hash,
    )


def panel_feature_catalog(workspace: Path, panel_snapshot_hash: str) -> FeatureCatalog:
    """The catalog a workspace Panel was built under; the shipped one when it names no other.

    Args:
        workspace: The workspace, whose `artifacts` hold the Panel's manifest.
        panel_snapshot_hash: The Panel.

    Returns:
        The catalog its lineage names, resolved by `feature_catalog_for`, else the shipped one
        (whose owner then refuses a Panel it does not describe, as before).
    """
    from alphalattice.foundation.data_layer.panel_storage import (  # lazy: on a Panel's read
        PanelArtifactResolver,
    )

    resolver = PanelArtifactResolver(workspace / "artifacts")
    try:
        panel = resolver.load_feature_panel_manifest(
            resolver.feature_panel_manifest_uri(panel_snapshot_hash)
        )
    except (FileNotFoundError, ValueError):
        return FeatureCatalog.load()
    recorded = str(panel.get("safe_summary", {}).get("lineage", {}).get("catalog_hash", ""))
    return feature_catalog_for(workspace, recorded) or FeatureCatalog.load()


def _keep(workspace: Path, catalog: FeatureCatalog) -> None:
    name = f"{blake3_filename(catalog.binding.catalog_hash)}.json"
    path = workspace / CATALOG_REVISIONS / name
    if path.is_file():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".json.tmp")
    staged.write_text(
        json.dumps(catalog.to_payload(), sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    replace_with_retry(staged, path)
    record_sealed(path, catalog.binding.catalog_hash)


__all__ = [
    "CATALOG_REVISIONS",
    "REGISTRY",
    "FeatureActivation",
    "FeatureExtensionRegistry",
    "activated_feature_specs",
    "feature_catalog_for",
    "panel_feature_catalog",
    "workspace_feature_catalog",
]
