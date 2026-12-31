"""Typed contracts for append-only Feature inputs used by future Panels."""

from __future__ import annotations

from datetime import date, datetime
from operator import itemgetter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import scoped_model_digest
from alphalattice.kernel.identity import BLAKE3_PATTERN

Hash = str


class _Contract(BaseModel):  # type: ignore[misc]
    model_config = ConfigDict(extra="forbid", frozen=True)


class PanelColumnClosureHead(_Contract):
    """The closure head of one column catalog a layered Panel's rows were composed from."""

    catalog_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    closure_head_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    closure_transition_cursor: int = Field(ge=0)


class PanelRecoveryClosureBinding(_Contract):
    """Bind a Panel snapshot to the closure and source state used to recover it.

    The factor rows are bound by ``panel_source_state_hash``. A Panel published while the factor
    rows had a closure of their own also names its head, and a layered catalog's each column's.
    """

    kind: Literal["PanelRecoveryClosureBinding"] = "PanelRecoveryClosureBinding"
    snapshot_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    panel_content_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    panel_binding_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    catalog_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    closure_head_hash: Hash | None = Field(
        default=None, pattern=BLAKE3_PATTERN, exclude_if=lambda value: value is None
    )
    closure_transition_cursor: int | None = Field(
        default=None, ge=0, exclude_if=lambda value: value is None
    )
    sector_map_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    listing_ids: tuple[str, ...]
    sessions: tuple[date, ...]
    factor_ids: tuple[str, ...]
    panel_source_state_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    column_closures: tuple[PanelColumnClosureHead, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    binding_hash: Hash = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_binding(self) -> PanelRecoveryClosureBinding:
        """Check recovery axes and binding content hash."""
        _validate_axes(self.listing_ids, self.sessions, self.factor_ids)
        _validate_hash(self, "binding_hash")
        return self


class SectorRevisionMapActivationReceipt(_Contract):
    """Record activation of a sector revision map and its Store receipt."""

    kind: Literal["SectorRevisionMapActivationReceipt"] = "SectorRevisionMapActivationReceipt"
    manifest_revision: Hash = Field(pattern=BLAKE3_PATTERN)
    sector_revision: Hash = Field(pattern=BLAKE3_PATTERN)
    sector_map_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    store_receipt_hash: Hash = Field(pattern=BLAKE3_PATTERN)
    changed: bool
    observed_at: datetime
    effective_session: date | None = Field(default=None, exclude_if=lambda value: value is None)
    """The session its reclassifications take effect from; absent before the rule."""
    receipt_hash: Hash = Field(pattern=BLAKE3_PATTERN)

    @model_validator(mode="after")  # type: ignore[untyped-decorator]
    def validate_receipt(self) -> SectorRevisionMapActivationReceipt:
        """Check activation clock and receipt content hash."""
        if self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("sector activation receipt clock must be timezone-aware")
        _validate_hash(self, "receipt_hash")
        return self


_ROW_KEY = itemgetter(0, 1)
"""A transition row's key: its session and listing."""


def _validate_axes(
    listing_ids: tuple[str, ...], sessions: tuple[date, ...], factor_ids: tuple[str, ...]
) -> None:
    if not listing_ids or len(listing_ids) != len(set(listing_ids)):
        raise ValueError("closure listing axis must be non-empty and unique")
    if not sessions or sessions != tuple(sorted(set(sessions))):
        raise ValueError("closure session axis must be sorted and unique")
    if not factor_ids or len(factor_ids) != len(set(factor_ids)):
        raise ValueError("closure factor axis must be non-empty and unique")


def _validate_hash(model: BaseModel, field_name: str) -> None:
    expected = scoped_model_digest(model, field_name, digest=canonical_hash)
    if getattr(model, field_name) != expected:
        raise ValueError(f"{model.__class__.__name__} identity is invalid")


__all__ = [
    "PanelColumnClosureHead",
    "PanelRecoveryClosureBinding",
    "SectorRevisionMapActivationReceipt",
]
