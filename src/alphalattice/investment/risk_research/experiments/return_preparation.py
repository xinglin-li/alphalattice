"""Prepare and prove causal Risk returns for a strategy's return-only parent."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from struct import pack
from typing import Any

from alphalattice.investment.risk_research.contracts import CausalRiskReturnSurface
from alphalattice.investment.risk_research.experiments.contracts import RISK_RETURN_PREPARATION_KIND
from alphalattice.investment.risk_research.experiments.development import RiskDevelopmentCancelled
from alphalattice.investment.risk_research.experiments.policy import enforce_execution_policy
from alphalattice.investment.risk_research.surfaces.artifacts import RiskArtifactStore
from alphalattice.investment.risk_research.surfaces.returns import CausalRiskReturnReader
from alphalattice.kernel.identity import blake3_filename, blake3_hex, identity_blake3, tagged_blake3
from alphalattice.protocols.research_authoring.contracts import (
    AuthoringError,
    DeskExecutionResult,
    DeskProgramCompilation,
    NumericalCallRecorder,
    ResearchExecutionEvidence,
    ResearchExperimentEnvelope,
    ResolvedResearchAuthority,
    SealedResearchProgram,
)

from . import window

_IDENTITY_VERSION = b"risk.return-surface/v1\0"
_METHOD = tagged_blake3(
    identity_blake3(
        _IDENTITY_VERSION
        + b"method\0"
        + pack(">II", window.REQUIRED_LOOKBACK_SESSIONS, window.REQUIRED_NEXT_SESSIONS)
    )
)
_CATALOG = tagged_blake3(identity_blake3(_IDENTITY_VERSION + b"catalog\0"))
_PARAMETER_DOMAIN = tagged_blake3(identity_blake3(_IDENTITY_VERSION + b"empty-parameters\0"))


class RiskReturnPreparation:
    """Compile a single return epoch and publish its input binding without fitting a model."""

    kind = RISK_RETURN_PREPARATION_KIND

    def __init__(
        self,
        provider: Callable[
            [ResolvedResearchAuthority],
            tuple[tuple[CausalRiskReturnSurface, ...], window.ReturnSurfaceFreshnessProbe],
        ],
        reader: CausalRiskReturnReader,
        *,
        cancelled: Callable[[], bool] | None = None,
    ) -> None:
        """Hold the prepared source provider and the reader that proves its return epoch."""
        self._provider = provider
        self._reader = reader
        self._cancelled = cancelled

    def compile_desk_program(
        self,
        *,
        envelope: ResearchExperimentEnvelope,
        document: Mapping[str, Any],
        authority: ResolvedResearchAuthority,
    ) -> DeskProgramCompilation:
        """Seal the requested return window and require an empty method declaration."""
        if document.get("risk") != {}:
            raise AuthoringError("risk_research.return_preparation_parameters_invalid")
        if authority.listing_scopes:
            raise AuthoringError("frozen_portfolio.single_return_epoch_required")
        enforce_execution_policy(envelope=envelope, planned_numerical_calls=0, adapter_bindings=())
        return DeskProgramCompilation(
            desk_program_hash=tagged_blake3(
                identity_blake3(
                    _IDENTITY_VERSION
                    + b"program\0"
                    + bytes.fromhex(blake3_hex(_METHOD))
                    + bytes.fromhex(blake3_hex(authority.authority_hash))
                )
            ),
            catalog_hash=_CATALOG,
            method_binding_hash=_METHOD,
            parameter_domain_hash=_PARAMETER_DOMAIN,
        )

    def execute(
        self,
        *,
        recorder: NumericalCallRecorder | None = None,
        program: SealedResearchProgram,
        document: Mapping[str, Any],
        authority: ResolvedResearchAuthority,
        output_workspace: Path,
    ) -> DeskExecutionResult:
        """Prove the selected surface against Market and record the binding for readback."""
        compiled = self.compile_desk_program(
            envelope=ResearchExperimentEnvelope.create(**document["experiment"]),
            document=document,
            authority=authority,
        )
        if compiled.desk_program_hash != program.desk_program_hash:
            raise AuthoringError("research_authoring.replay_identity_mismatch")
        if self._cancelled is not None and self._cancelled():
            raise RiskDevelopmentCancelled("risk_research.cancelled_during_input_preparation")
        surfaces, freshness = self._provider(authority)
        surface = window.select_return_surface_for_authority(authority=authority, surfaces=surfaces)
        binding, _ = window.resolve_development_input_binding(
            authority=authority,
            return_surface=surface,
            return_reader=self._reader,
            freshness_probe=freshness,
        )
        if self._cancelled is not None and self._cancelled():
            raise RiskDevelopmentCancelled("risk_research.cancelled_during_input_preparation")
        store = RiskArtifactStore(output_workspace)
        descriptor = store.publish_json(
            category=window.RISK_INPUT_BINDING_CATEGORY,
            payload=binding.model_dump(mode="json"),
            identity_field="input_binding_hash",
        )
        return DeskExecutionResult(
            disposition="COMPUTED",
            artifact_uris=(descriptor.uri,),
            formation_sessions=binding.formation_sessions,
            numerical_call_count=0,
            desk_input_binding_hash=binding.input_binding_hash,
        )


class RiskReturnPreparationVerifier:
    """Reopen the sealed binding and its exact return body from the admitted artifact root."""

    kind = RISK_RETURN_PREPARATION_KIND

    def __init__(self, artifacts: Path) -> None:
        """Bind readback to the Host's artifact directory."""
        self._artifacts = artifacts
        self.verified_binding: window.RiskDevelopmentInputBinding | None = None

    def verify(
        self,
        *,
        output_workspace: Path,
        program: SealedResearchProgram,
        evidence: ResearchExecutionEvidence,
        authority: ResolvedResearchAuthority | None,
    ) -> None:
        """Verify the persisted input binding and reopen the sealed window it names."""
        self.verified_binding = None
        if authority is None or authority.execution_input_binding_hash is None:
            raise AuthoringError("research_authoring.evidence_input_binding_authority_mismatch")
        if len(evidence.artifact_uris) != 1 or evidence.numerical_call_count != 0:
            raise AuthoringError("risk_research.return_preparation_evidence_invalid")
        binding = window.RiskDevelopmentInputBinding.model_validate(
            RiskArtifactStore(output_workspace).load_json(
                category=window.RISK_INPUT_BINDING_CATEGORY,
                uri=evidence.artifact_uris[0],
                identity_field="input_binding_hash",
            )
        )
        if (
            binding.input_binding_hash != evidence.desk_input_binding_hash
            or binding.authority_hash != program.authority_hash
            or binding.authority_hash != authority.authority_hash
            or binding.formation_sessions != evidence.formation_sessions
        ):
            raise AuthoringError("research_authoring.evidence_input_binding_mismatch")
        reader = CausalRiskReturnReader(
            self._artifacts
            / "research-risk-inputs"
            / blake3_filename(authority.execution_input_binding_hash)
        )
        reader.verify_closure(binding.return_surface_hash)
        surface = reader.artifacts.load_manifest(binding.return_surface_hash)
        if surface.surface_hash != binding.return_surface_hash:
            raise AuthoringError("risk_research.return_surface_identity_mismatch")
        proved, _ = window.resolve_development_input_binding(
            authority=authority,
            return_surface=surface,
            return_reader=reader,
            # Durable replay checks the recorded watermark. Execution first checks live
            # freshness from its admitted Market source.
            freshness_probe=lambda **_: binding.return_surface_source_watermark_hash,
        )
        if proved != binding:
            raise AuthoringError("research_authoring.evidence_input_binding_mismatch")
        self.verified_binding = binding
