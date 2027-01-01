"""The kept identities of Panels and sector maps, and the pointers that find them."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import cast

from pydantic import BaseModel

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.sealing import seal_payload_digest
from alphalattice.foundation.feature_engine.panels.closure_artifacts import (
    PanelClosureArtifactStore,
)
from alphalattice.foundation.feature_engine.panels.closure_contracts import (
    durable_payload,
)
from alphalattice.foundation.feature_engine.panels.feature_closure_contracts import (
    PanelRecoveryClosureBinding,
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


__all__ = ["FeatureClosureLedger", "identified"]
