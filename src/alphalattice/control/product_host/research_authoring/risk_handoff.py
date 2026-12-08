"""Bind installed Risk research to one sealed local input, never today's workspace."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml  # type: ignore[import-untyped]
from pydantic import ValidationError

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.project_layout import resolve_playpen_root
from alphalattice.capabilities.domain_contracts.sector_treatment import SECTOR_HISTORY_FORWARD
from alphalattice.capabilities.quant.sector_history import reclassification_payload
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.composition.research_authoring import (
    build_research_program_workflow,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceExperimentInput,
)
from alphalattice.control.product_host.research_authoring.authority import (
    WorkspaceResearchAuthorityResolver,
)
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    PROFILE,
    PreparedInputAuthority,
    factor_input_paths,
    input_experiment_envelope,
    normalize_input_document,
    read_factor_bundle,
)
from alphalattice.control.product_host.storage.inventory import (
    StorageInventoryError,
    require_storage_capacity,
)
from alphalattice.control.research_program.authoring.workflow import ResearchProgramWorkflow
from alphalattice.control.task_control.child import ChildInterrupted, ChildRefused, run_in_child
from alphalattice.control.task_control.contracts import failure_code_from
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.foundation.feature_engine.contracts import PanelSourceExclusion
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.investment.risk_research.contracts import CausalRiskReturnSurface
from alphalattice.investment.risk_research.estimators.capability import CANONICAL_NO_RANDOMNESS_SEED
from alphalattice.investment.risk_research.estimators.catalog import (
    build_installed_risk_estimator_catalog,
)
from alphalattice.investment.risk_research.estimators.domains import COVARIANCE_RECIPE_SCHEMA_ID
from alphalattice.investment.risk_research.experiments.contracts import (
    RISK_EXPERIMENT_KIND,
    RISK_RETURN_PREPARATION_KIND,
)
from alphalattice.investment.risk_research.experiments.development import RiskDevelopmentCancelled
from alphalattice.investment.risk_research.experiments.development_artifacts import (
    admit_kept_covariance,
)
from alphalattice.investment.risk_research.experiments.formation_selection import (
    FormationSelectionPolicy,
    eligible_formation_sessions,
    select_formation_sessions,
)
from alphalattice.investment.risk_research.experiments.policy import enforce_execution_policy
from alphalattice.investment.risk_research.experiments.window import (
    REQUIRED_LOOKBACK_SESSIONS,
    REQUIRED_NEXT_SESSIONS,
    ReturnSurfaceFreshnessProbe,
)
from alphalattice.investment.risk_research.surfaces.returns import (
    CausalRiskReturnReader,
    CausalRiskReturnSurfacePublisher,
)
from alphalattice.kernel.identity import blake3_filename
from alphalattice.protocols.research_authoring.contracts import (
    AuthoringError,
    DeskExperimentCompiler,
    DeskExperimentExecutor,
    ResearchExperimentEnvelope,
    ResolvedListingScope,
    ResolvedResearchAuthority,
)

if TYPE_CHECKING:
    from alphalattice.investment.risk_research.experiments.execution import (
        RiskDevelopmentExecution,
    )
    from alphalattice.investment.risk_research.experiments.observation import (
        NumericalCallCounter,
    )

ROOT = resolve_playpen_root(Path(__file__))

_CANCEL_PROBE_EVERY = 32
"""Listings between two cancellation probes while causal returns are prepared.

One probe is one Task-registry read (about ten milliseconds); a 466-listing
input reported 466 of them, which was half of its preparation. A cancellation
is observed at a probe or, after the last probe, at the first chunk boundary
of the estimation build; a return surface published in between is kept.
"""


def _capacity(workspace: Path, additional: int) -> None:
    try:
        require_storage_capacity(workspace, additional_bytes=additional)
    except StorageInventoryError as error:
        raise AuthoringError(error.failure_code) from error


@dataclass
class _ReturnInputs:
    session: WorkspaceApplicationSession
    source: Path
    artifact_root: Path
    panel_ref: str
    listing_count: int
    session_count: int
    required_sessions: tuple[date, ...]
    required_listing_ids: tuple[str, ...]
    reader: CausalRiskReturnReader
    cancelled: Callable[[], bool] | None = None

    def published_surfaces(self) -> tuple[CausalRiskReturnSurface, ...]:
        """Called only by admitted execution; PLAN cannot build returns."""
        return self._publish(self.required_sessions, self.required_listing_ids)

    def for_authority(
        self, authority: ResolvedResearchAuthority
    ) -> tuple[tuple[CausalRiskReturnSurface, ...], ReturnSurfaceFreshnessProbe]:
        first = self.required_sessions.index(authority.sessions[0]) - REQUIRED_LOOKBACK_SESSIONS - 1
        stop = self.required_sessions.index(authority.sessions[-1]) + REQUIRED_NEXT_SESSIONS + 1
        if first < 0 or stop > len(self.required_sessions):
            raise AuthoringError("risk_research.return_scope_outside_request")
        required = self.required_sessions[first:stop]
        surfaces = self._publish(required, authority.ordered_listing_ids)
        market = MarketDataRepository(self.source)
        manifest = market.load_universe_manifest_revision(authority.universe_revision_sha256)

        def freshness(*, through: date) -> str:
            return str(
                market.execution_source_watermark(
                    manifest, through=through, listing_ids=authority.ordered_listing_ids
                )["watermark_hash"]
            )

        return surfaces, freshness

    def _publish(
        self, required_sessions: tuple[date, ...], listing_ids: tuple[str, ...]
    ) -> tuple[CausalRiskReturnSurface, ...]:
        from .execution import WorkspaceReturnSurfaceProvider  # lazy: execution

        provider = WorkspaceReturnSurfaceProvider(self.artifact_root)
        try:
            surfaces = provider.published_surfaces()
        except AuthoringError as error:
            if str(error) != "research_authoring.return_surface_unavailable":
                raise
            surfaces = ()
        surfaces = tuple(
            surface
            for surface in surfaces
            if (
                surface.epoch.ordered_listing_ids == listing_ids
                and surface.first_formation_session == required_sessions[1]
                and surface.last_formation_session == required_sessions[-1]
            )
        )
        if not surfaces:
            _capacity(
                self.session.workspace,
                len(listing_ids) * len(required_sessions) * 256,
            )

            probes = 0

            def progress(_message: str) -> None:
                # The publisher reports every listing; the cancellation probe
                # reads the Task registry, so it is consulted on the first
                # listing and every 32nd after it rather than on all of them.
                nonlocal probes
                probes += 1
                if (
                    self.cancelled is not None
                    and (probes == 1 or probes % _CANCEL_PROBE_EVERY == 0)
                    and self.cancelled()
                ):
                    raise RiskDevelopmentCancelled(
                        "risk_research.cancelled_during_input_preparation"
                    )

            surface, _ = CausalRiskReturnSurfacePublisher(
                store=MarketDataRepository(self.source),
                resolver=ArtifactResolver(self.source / "artifacts"),
                artifact_root=self.artifact_root,
                mutation_gate=self.session.mutation_gate,
                progress=progress,
            ).publish(
                panel_manifest_ref=self.panel_ref,
                market_profile_id=PROFILE,
                required_sessions=required_sessions,
                required_listing_ids=listing_ids,
            )
            surfaces = (surface,)
        # Proved through the execution's own reader, so the window reads that
        # follow reuse the proof instead of verifying every chunk again.
        for surface in surfaces:
            self.reader.verify_closure(surface.surface_hash)
        return surfaces


def risk_controls(
    session: WorkspaceApplicationSession,
    binding: ResearchWorkspaceExperimentInput,
    *,
    kind: str = RISK_EXPERIMENT_KIND,
    windows: Sequence[dict[str, Any]] = (),
) -> dict[str, Any]:
    """Project installed Risk parameter choices and causal lookback/realized-session bounds.

    Args:
        session: Retained workspace task session.
        binding: Exact admitted research input.
        kind: The offered Risk operation on this input.
        windows: Matured book windows and their required return history.

    Returns:
        Risk draft/template and installed parameter/date controls with development-only claim
        limits.

    Raises:
        AuthoringError: Input history cannot support the required lookback and next outcome session.
    """
    bundle = read_factor_bundle(session.workspace, binding.binding_hash)
    eligible = eligible_formation_sessions(
        available=bundle.sessions[1:],
        lookback_sessions=REQUIRED_LOOKBACK_SESSIONS,
        next_sessions=REQUIRED_NEXT_SESSIONS,
    )
    if not eligible:
        raise AuthoringError("risk_research.insufficient_input_history")
    returns_only = kind == RISK_RETURN_PREPARATION_KIND
    domain = (
        None
        if returns_only
        else build_installed_risk_estimator_catalog().parameter_domain(COVARIANCE_RECIPE_SCHEMA_ID)
    )
    envelope = input_experiment_envelope(
        bundle,
        kind=kind,
        maximum_candidates=1,
        seed=CANONICAL_NO_RANDOMNESS_SEED,
    )
    template = {"experiment": envelope}
    start = (
        min(window["formation_history"]["start"] or window["start"] for window in windows)
        if windows
        else str(eligible[max(0, len(eligible) - 21)])
    )
    end = max(window["end"] for window in windows) if windows else str(eligible[-1])
    envelope["sessions"].update(start=start, end=end)
    template["risk"] = {}
    if domain is not None:
        parameters = {axis.name: axis.default for axis in domain.axes if len(axis.admissible) > 1}
        template["risk"]["estimator"] = {
            "capability": domain.recipe_schema_id,
            "parameters": parameters,
        }
    controls = [
        {
            "path": ["experiment", "sessions", key],
            "label": label,
            "type": "date",
            "value": envelope["sessions"][key],
            "min": str(eligible[0]),
            "max": str(eligible[-1]),
        }
        for key, label in (
            ("start", "First evaluated formation"),
            ("end", "Last evaluated formation"),
        )
    ]
    controls.extend(
        {
            "path": ["risk", "estimator", "parameters", axis.name],
            "label": axis.name.replace("_", " "),
            "type": "select",
            "options": list(axis.admissible),
            "value": axis.default,
            "help": "Only the installed Risk parameter domain is admitted.",
        }
        for axis in (domain.axes if domain is not None else ())
        if len(axis.admissible) > 1
    )
    controls.append(
        {
            "path": ["experiment", "sessions", "as_of", "session"],
            "label": (
                "Return cutoff (official close)"
                if returns_only
                else "Diagnostic cutoff (official close)"
            ),
            "type": "date",
            "value": envelope["sessions"]["as_of"]["session"],
            "max": str(bundle.sessions[-1]),
            "help": "Must include the realized next session; no later observation is used.",
        }
    )
    return {
        "status": "READY",
        "input_id": binding.input_id,
        "input_binding_hash": binding.binding_hash,
        "method": kind,
        "template": template,
        "yaml": yaml.safe_dump(template, sort_keys=False),
        "controls": controls,
        "limits": [
            "RETURN_SURFACE_ONLY" if returns_only else "DEVELOPMENT_DIAGNOSTICS_ONLY",
            "CURRENT_UNIVERSE_NON_PIT",
            "NO_PORTFOLIO_ALLOCATION_CHANGE",
        ],
    }


def risk_workflow(
    *,
    session: WorkspaceApplicationSession,
    binding: ResearchWorkspaceExperimentInput,
    document: Mapping[str, Any],
    cancelled: Callable[[], bool] | None = None,
    returns_ready: Callable[[Path, str], None] | None = None,
) -> tuple[ResearchProgramWorkflow, ResolvedResearchAuthority, dict[str, Any], dict[str, Any]]:
    """Resolve exact historical Risk scope and compose its causal return/estimator workflow.

    Historical membership and Panel exclusions determine per-formation listing scopes. Required raw
    return history ends at the last admitted realized next session; the shared reader verifies the
    surfaces consumed by execution.

    Args:
        session: Retained workspace writer/task session.
        binding: Exact admitted research input.
        document: Explicit authored Risk declaration.
        cancelled: Optional explicit cancellation callback.
        returns_ready: Observer of the existing single surface after Risk proves its inputs.

    Returns:
        Workflow, exact authority, statistical/source preparation preview and normalized
        declaration.

    Raises:
        AuthoringError: Official-close kind, realized cutoff, universe epoch, listing support or
            execution budget is inadmissible.
    """
    from alphalattice.investment.risk_research.experiments.compiler import (  # lazy: a Risk compile
        RiskExperimentCompiler,
    )
    from alphalattice.investment.risk_research.experiments.execution import (  # lazy: a Risk run
        RiskExperimentExecutor,
    )
    from alphalattice.investment.risk_research.experiments.return_preparation import (  # lazy: run
        RiskReturnPreparation,
    )

    from .execution import _sector_by_listing_id  # lazy: execution

    bundle = read_factor_bundle(session.workspace, binding.binding_hash)
    source, _ = factor_input_paths(session.workspace, binding.binding_hash)
    normalized = normalize_input_document(document, binding, bundle, section_name="risk")
    envelope = ResearchExperimentEnvelope.create(**normalized["experiment"])
    returns_only = envelope.kind == RISK_RETURN_PREPARATION_KIND
    if envelope.kind not in {RISK_EXPERIMENT_KIND, RISK_RETURN_PREPARATION_KIND} or (
        envelope.sessions.as_of.phase.name != "OFFICIAL_CLOSE"
    ):
        raise AuthoringError("risk_research.official_close_development_required")
    authority = WorkspaceResearchAuthorityResolver(workspace=source).resolve(envelope)
    available = bundle.sessions[1:]
    formations = select_formation_sessions(
        policy=FormationSelectionPolicy.bound_authority(),
        available=available,
        requested_sessions=authority.sessions,
        lookback_sessions=REQUIRED_LOOKBACK_SESSIONS,
        next_sessions=REQUIRED_NEXT_SESSIONS,
    )
    next_session = available[available.index(formations[-1]) + REQUIRED_NEXT_SESSIONS]
    if next_session > envelope.sessions.as_of.session:
        raise AuthoringError("risk_research.realized_diagnostic_after_cutoff")
    # One preceding raw open is needed for the first lookback return. A
    # historical Risk question must not demand unrelated observations after
    # its final realized session (for example from a later-delisted member).
    first_raw = bundle.sessions.index(formations[0]) - REQUIRED_LOOKBACK_SESSIONS - 1
    required_sessions = bundle.sessions[first_raw : bundle.sessions.index(next_session) + 1]
    market = MarketDataRepository(source, cutoff_us=envelope.sessions.as_of.selection_cutoff_us)
    manifest = market.load_universe_manifest_revision(authority.universe_revision_sha256)
    if manifest.profile.market_profile_id != PROFILE:
        raise AuthoringError("risk_research.input_universe_epoch_mismatch")
    panel = ArtifactResolver(source / "artifacts").load_feature_panel_manifest(
        str(authority.panel_manifest_ref)
    )
    schedule = market.membership_schedule(
        PROFILE,
        sessions=formations,
        fallback_listing_ids=tuple(item.listing_id for item in manifest.listings),
    )
    exclusions = tuple(
        PanelSourceExclusion.from_payload(item)
        for item in panel.get("safe_summary", {}).get("membership", {}).get("source_exclusions", ())
    )
    scopes: list[ResolvedListingScope] = []
    for day in formations:
        eligible = set(schedule.members(day)) - {
            item.listing_id for item in exclusions if item.first_session <= day <= item.last_session
        }
        listings = tuple(
            listing for listing in authority.ordered_listing_ids if listing in eligible
        )
        if not listings:
            raise AuthoringError("risk_research.estimation_scope_empty")
        if scopes and scopes[-1].ordered_listing_ids == listings:
            prior = scopes.pop()
            scopes.append(
                ResolvedListingScope(
                    first_session=prior.first_session,
                    last_session=day,
                    ordered_listing_ids=listings,
                )
            )
        else:
            scopes.append(
                ResolvedListingScope(
                    first_session=day, last_session=day, ordered_listing_ids=listings
                )
            )
    selected_ids = {listing for scope in scopes for listing in scope.ordered_listing_ids}
    authority = ResolvedResearchAuthority.create(
        **{
            **authority.model_dump(exclude={"authority_hash"}),
            "ordered_listing_ids": tuple(
                v for v in authority.ordered_listing_ids if v in selected_ids
            ),
            "listing_scopes": tuple(scopes) if len(scopes) > 1 else (),
        }
    )
    sector_labels, _coverage_hash = _sector_by_listing_id(
        workspace=source,
        market_profile_id=PROFILE,
        panel_manifest=panel,
        listing_ids=authority.ordered_listing_ids,
    )
    sector_revision = str(panel["safe_summary"]["lineage"]["sector_revision"])
    source_hash = str(
        canonical_hash(
            {
                "input": binding.binding_hash,
                "sector": sector_revision,
                "sector_map": dict(sector_labels),
                **reclassification_payload(sector_labels),
                "return_sessions": (required_sessions[0], required_sessions[-1]),
                "risk_listing_ids": authority.ordered_listing_ids,
                **(
                    {"risk_listing_scopes": [scope.model_dump(mode="json") for scope in scopes]}
                    if len(scopes) > 1
                    else {}
                ),
            }
        )
    )
    authority = ResolvedResearchAuthority.create(
        **{
            **authority.model_dump(exclude={"authority_hash", "execution_input_binding_hash"}),
            "execution_input_binding_hash": source_hash,
        }
    )
    artifact_root = (
        session.workspace / "artifacts/research-risk-inputs" / blake3_filename(source_hash)
    )

    def freshness(*, through: date) -> str:
        return str(
            market.execution_source_watermark(
                manifest, through=through, listing_ids=authority.ordered_listing_ids
            )["watermark_hash"]
        )

    # One reader for this workflow: the surfaces it proves for the Host are
    # the surfaces the executor reads.
    reader = CausalRiskReturnReader(artifact_root)
    return_inputs = _ReturnInputs(
        session,
        source,
        artifact_root,
        str(authority.panel_manifest_ref),
        len(authority.ordered_listing_ids),
        len(bundle.sessions),
        required_sessions,
        authority.ordered_listing_ids,
        reader,
        cancelled,
    )
    executors: tuple[DeskExperimentExecutor, ...]
    compilers: tuple[DeskExperimentCompiler, ...]
    if returns_only:
        preparation = RiskReturnPreparation(
            return_inputs.for_authority, reader, cancelled=cancelled
        )
        executors, compilers = (preparation,), (preparation,)
    else:
        catalog = build_installed_risk_estimator_catalog()
        enforce_execution_policy(
            envelope=envelope,
            planned_numerical_calls=len(formations),
            adapter_bindings=tuple(v.describe_numerical_binding() for v in catalog.adapters),
        )
        executor = RiskExperimentExecutor(
            surface_provider=return_inputs,
            scope_provider=return_inputs.for_authority,
            return_reader=reader,
            sector_by_listing_id=sector_labels,
            freshness_probe=freshness,
            estimators=catalog,
            develop=_developed_in_child(
                session.workspace,
                artifact_root,
                returns_ready if not authority.listing_scopes else None,
            ),
        )
        if cancelled is not None:
            executor.set_cancellation_check(cancelled)
        executors, compilers = (executor,), (RiskExperimentCompiler(catalog),)
    workflow = build_research_program_workflow(
        workspace=source,
        workspace_root=session.workspace,
        executors=executors,
        compilers=compilers,
        authority=PreparedInputAuthority(envelope, authority),
        verifier_kinds=(envelope.kind,),
    )
    preview = {
        "statistical_start": str(formations[0]),
        "statistical_end": str(formations[-1]),
        "statistical_session_count": len(formations),
        "latest_outcome_session": str(next_session),
        "listing_count": len(authority.ordered_listing_ids),
        "listing_scopes": [scope.model_dump(mode="json") for scope in scopes],
        "lookback_sessions": REQUIRED_LOOKBACK_SESSIONS,
        "sector_revision": sector_revision,
        "source_hash": source_hash,
        "expected_numerical_calls": 0 if returns_only else len(formations),
        "interval_semantics": (
            "Exact evaluated formations with causal lookback and one realized next session."
        ),
        "source_preparation": "SEALED_LOCAL_RETURNS_SHARED_BY_INPUT",
        "limitations": [
            "POST_OBSERVED_DEVELOPMENT",
            "CURRENT_SECTOR_SNAPSHOT_NON_PIT"
            if not sector_labels.reclassifications
            else SECTOR_HISTORY_FORWARD,
        ],
    }
    return workflow, authority, preview, normalized


def _developed_in_child(
    workspace: Path,
    artifact_root: Path,
    returns_ready: Callable[[Path, str], None] | None = None,
) -> Callable[..., RiskDevelopmentExecution]:
    """Run each development build in the Task's own process (`develop_risk_in_child`).

    Its estimates and evaluations hold the numerical libraries at one thread, a limit that is the
    process's: in the Host it would narrow a study running beside it. The child is the Task's
    worker, which the Task's cancel and end stop; the reader and the storage check are rebuilt
    there from the workspace, and the build's evidence is written to the study's output folder
    as here.
    """

    def develop(
        *,
        return_reader: CausalRiskReturnReader,
        return_surface: CausalRiskReturnSurface,
        counter: NumericalCallCounter,
        cancel_requested: Callable[[], bool] | None,
        reserve_output: Callable[[int], None] | None,
        **arguments: Any,
    ) -> RiskDevelopmentExecution:
        del return_reader, counter, reserve_output  # the child's own: one reader, one count
        # The executor has admitted the exact surface and proved its source freshness and axis.
        # Its covariance child can now run while a reader uses those already sealed returns.
        if returns_ready is not None:
            returns_ready(artifact_root, return_surface.surface_hash)
        try:
            answer: RiskDevelopmentExecution = run_in_child(
                f"{__name__}:develop_risk_in_child",
                {
                    **arguments,
                    "return_surface": return_surface,
                    "workspace": workspace,
                    "artifact_root": artifact_root,
                },
                cancelled=cancel_requested,
            )
        except (ChildRefused, ChildInterrupted) as failure:
            if failure.type_name == RiskDevelopmentCancelled.__name__:
                raise RiskDevelopmentCancelled(str(failure)) from None
            raise
        # The child holds no history, so it kept its chunks; it has answered, so it writes no
        # more. A stopped or refused build's chunks stay kept, for its resume or the upgrade.
        admit_kept_covariance(arguments["output_workspace"])
        return answer

    return develop


def develop_risk_in_child(
    *,
    workspace: Path,
    artifact_root: Path,
    cancelled: Callable[[], bool],
    **arguments: Any,
) -> RiskDevelopmentExecution:
    """The child's side: one development build; a refusal crosses as its code, which the study's
    stage records."""
    from alphalattice.investment.risk_research.experiments.execution import (  # lazy: a Risk run
        RiskDevelopmentExecutor,
    )

    try:
        return RiskDevelopmentExecutor().execute(
            **arguments,
            return_reader=CausalRiskReturnReader(artifact_root),
            cancel_requested=cancelled,
            reserve_output=lambda size: _capacity(workspace, size),
        )
    except ValidationError as error:  # a contract's report: its first message is its code
        raise AuthoringError(failure_code_from(error)) from None
