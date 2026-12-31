"""The kept identities of Panels and sector maps, and the pointers that find them."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from pydantic import BaseModel

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_payload_digest
from alphalattice.capabilities.quant.sector_history import SectorHistory, SectorReclassification
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    SectorRevisionMap,
    durable_payload,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_contracts import (
    PanelRecoveryClosureBinding,
    SectorRevisionMapActivationReceipt,
)
from alphalattice.kernel.identity import blake3_filename


class FeatureClosureLedger:
    """Own the Panels' recovery bindings and the sector maps, each found by a pointer."""

    def __init__(self, artifact_store: PanelClosureArtifactStore) -> None:
        """Bind immutable closure storage and its operational pointers."""
        self._store = artifact_store

    def publish_panel_binding(self, binding: PanelRecoveryClosureBinding) -> None:
        """Publish a recovery binding and index it by snapshot."""
        self.publish_model("panel-recovery-bindings", binding.binding_hash, binding)
        self._write_pointer(
            self._pointer_name("panel-bindings", binding.snapshot_hash),
            {"binding_hash": binding.binding_hash},
        )

    def panel_binding(self, snapshot_hash: str) -> PanelRecoveryClosureBinding | None:
        """Load the recovery closure binding indexed by snapshot."""
        payload = self._pointer("panel-bindings", snapshot_hash)
        if payload is None:
            return None
        return self._store.load_model(
            category="panel-recovery-bindings",
            content_hash=str(payload["binding_hash"]),
            model=PanelRecoveryClosureBinding,
        )

    def publish_sector_map(self, sector_map: SectorRevisionMap) -> None:
        """Publish an immutable sector revision map."""
        self.publish_model("sector-maps", sector_map.map_hash, sector_map)

    def publish_sector_activation(self, receipt: SectorRevisionMapActivationReceipt) -> None:
        """Publish activation evidence and point the revision to its map."""
        self.publish_model("sector-activation-receipts", receipt.receipt_hash, receipt)
        marker_hash = canonical_hash(
            {
                "kind": "SectorRevisionMapActivationMarker",
                "sector_revision": receipt.sector_revision,
                "sector_map_hash": receipt.sector_map_hash,
                "receipt_hash": receipt.receipt_hash,
            }
        )
        self._store.publish_json(
            category="sector-activation-markers",
            content_hash=marker_hash,
            payload={
                "kind": "SectorRevisionMapActivationMarker",
                "sector_revision": receipt.sector_revision,
                "sector_map_hash": receipt.sector_map_hash,
                "receipt_hash": receipt.receipt_hash,
                "marker_hash": marker_hash,
            },
        )
        self._write_pointer(
            self._pointer_name("sector-maps", receipt.sector_revision),
            {"sector_map_hash": receipt.sector_map_hash},
        )

    def sector_map(self, sector_revision: str) -> SectorRevisionMap:
        """The map a sector revision was activated with."""
        payload = self._pointer("sector-maps", sector_revision)
        if payload is None:
            raise ValueError("feature_closure.sector_map_capture_failed")
        map_hash = str(payload["sector_map_hash"])
        sector_map = self._store.load_model(
            category="sector-maps", content_hash=map_hash, model=SectorRevisionMap
        )
        if sector_map.sector_revision != sector_revision:
            raise ValueError("feature_closure.sector_map_capture_failed")
        return sector_map

    def publish_model(self, category: str, content_hash: str, model: BaseModel) -> None:
        """Publish and read back a content-addressed closure model."""
        self._publish_models(((category, content_hash, model),))

    def _publish_models(self, models: tuple[tuple[str, str, BaseModel], ...]) -> None:
        """Admit the immutable records of one ledger step in one catalog commit."""
        self._store.publish_proofs(
            [
                (category, content_hash, durable_payload(model))
                for category, content_hash, model in models
            ]
        )
        for category, content_hash, model in models:
            loaded = self._store.load_model(
                category=category, content_hash=content_hash, model=type(model)
            )
            if loaded != model:
                raise ValueError("feature_closure.closure_readback_failed")

    @staticmethod
    def _pointer_name(group: str, identity: str) -> str:
        try:
            name = blake3_filename(identity)
        except ValueError as error:
            raise ValueError("Feature closure pointer identity is invalid") from error
        return f"feature-ledger/operational/{group}/{name}.json"

    def _pointer(self, group: str, identity: str) -> dict[str, object] | None:
        """The pointer's payload, or None when the ledger holds none."""
        data = self._store.files.read(self._pointer_name(group, identity))
        return None if data is None else _pointer_payload(data)

    def _write_pointer(self, name: str, payload: Mapping[str, object]) -> None:
        serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        # A pointer republished with the bytes it already holds is left as it
        # is. The daily update rebinds the same sector evidence on every
        # one-listing cycle, and each needless replace is one more instant in
        # which a momentary Windows sharing violation can stop the Task.
        files = self._store.files
        if files.read(name) == serialized:
            return
        # A changed pointer replaces the old one whole (in a folder, staged and replaced within
        # a bound, a persistent sharing violation raised with the previous pointer in place).
        files.write(name, serialized)
        # Published only once the existing reader accepts what it holds.
        held = files.read(name)
        if held is None or _pointer_payload(held) != dict(payload):
            raise ValueError("Feature closure pointer readback failed")


def _pointer_payload(data: bytes) -> dict[str, object]:
    payload = json.loads(data.decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Feature closure pointer is invalid")
    return payload


def identified[Model: BaseModel](
    model: type[Model], values: Mapping[str, object], identity_field: str
) -> Model:
    """Validate a model with a content hash derived from its payload."""
    provisional = model.model_construct(**values, **{identity_field: "0" * 64})
    identity = durable_payload(provisional, exclude={identity_field})
    digest = seal_payload_digest(identity_field, identity, digest=canonical_hash)
    return cast(Model, model.model_validate({**values, identity_field: digest}))


def sector_history_as_of(store: PanelClosureArtifactStore, sector_revision: str) -> SectorHistory:
    """The Sector each session reads as of one revision: its map, then the reclassifications.

    Rebuilt from the maps the ledger keeps with their activation receipts, in observation order
    a receipt with an effective session records each listing whose Sector its map
    changed from the one before; a receipt without one, written before the forward rule, folds
    its changes into the backfill, as the Panels built then published them.

    Args:
        store: The Panel closure store.
        sector_revision: The revision the history ends at.

    Returns:
        The history over that revision's listings.

    Raises:
        ValueError: `feature_closure.sector_map_capture_failed` when the revision has no single
            map, a receipt names a map the store does not hold, or no receipt activated the
            revision while a later one recorded a reclassification.
    """
    maps = store.find_models(category="sector-maps", model=SectorRevisionMap, matches=_every)
    by_hash = {value.map_hash: value for value in maps}
    target = [value for value in maps if value.sector_revision == sector_revision]
    if len(target) != 1:
        raise ValueError("feature_closure.sector_map_capture_failed")
    receipts = sorted(
        store.find_models(
            category="sector-activation-receipts",
            model=SectorRevisionMapActivationReceipt,
            matches=_every,
        ),
        key=lambda value: (value.observed_at, value.receipt_hash),
    )
    current = {entry.listing_id: entry.sector_name for entry in target[0].entries}
    if not any(value.sector_revision == sector_revision for value in receipts):
        if any(value.effective_session is not None for value in receipts):
            raise ValueError("feature_closure.sector_map_capture_failed")
        return SectorHistory(current_revision=sector_revision, current=current)
    held: dict[str, str] = {}
    found: list[SectorReclassification] = []
    for receipt in receipts:
        activated = by_hash.get(receipt.sector_map_hash)
        if activated is None:
            raise ValueError("feature_closure.sector_map_capture_failed")
        entries = {entry.listing_id: entry.sector_name for entry in activated.entries}
        if receipt.effective_session is not None:
            found.extend(
                SectorReclassification(
                    listing_id=listing_id,
                    effective_session=receipt.effective_session,
                    prior_sector=held[listing_id],
                    sector=sector,
                )
                for listing_id, sector in sorted(entries.items())
                if listing_id in held and held[listing_id] != sector
            )
        held.update(entries)
        if receipt.sector_revision == sector_revision:
            break
    return SectorHistory(
        current_revision=sector_revision,
        current=current,
        reclassifications=tuple(
            sorted(
                (item for item in found if item.listing_id in current),
                key=lambda item: (item.effective_session, item.listing_id),
            )
        ),
    )


def copy_sector_history(
    source: PanelClosureArtifactStore, target: PanelClosureArtifactStore, sector_revision: str
) -> SectorHistory:
    """Copy what `sector_history_as_of` reads for one revision, so the target answers the same.

    The revision's map, and each activation receipt observed up to the revision's own with the
    map it names; a store whose receipts do not name the revision gives its map alone.

    Args:
        source: The store the history is read from.
        target: The store it is copied into.
        sector_revision: The revision the history ends at.

    Returns:
        The history, as both stores answer it.

    Raises:
        ValueError: `feature_closure.sector_map_capture_failed` as `sector_history_as_of` raises
            it, or when the target then answers another history.
    """
    history = sector_history_as_of(source, sector_revision)
    maps = {
        value.map_hash: value
        for value in source.find_models(
            category="sector-maps", model=SectorRevisionMap, matches=_every
        )
    }
    receipts = sorted(
        source.find_models(
            category="sector-activation-receipts",
            model=SectorRevisionMapActivationReceipt,
            matches=_every,
        ),
        key=lambda value: (value.observed_at, value.receipt_hash),
    )
    named = [value for value in maps.values() if value.sector_revision == sector_revision]
    if any(value.sector_revision == sector_revision for value in receipts):
        for receipt in receipts:
            named.append(maps[receipt.sector_map_hash])
            target.publish_json(
                category="sector-activation-receipts",
                content_hash=receipt.receipt_hash,
                payload=durable_payload(receipt),
            )
            if receipt.sector_revision == sector_revision:
                break
    for value in named:
        target.publish_json(
            category="sector-maps", content_hash=value.map_hash, payload=durable_payload(value)
        )
    if sector_history_as_of(target, sector_revision) != history:
        raise ValueError("feature_closure.sector_map_capture_failed")
    return history


def _every(_value: object) -> bool:
    return True


__all__ = ["FeatureClosureLedger", "copy_sector_history", "identified", "sector_history_as_of"]
