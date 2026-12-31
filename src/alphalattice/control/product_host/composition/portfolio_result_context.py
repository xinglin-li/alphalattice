"""Source-bound reading context for a saved canonical Portfolio, never execution."""

from __future__ import annotations

import json
from bisect import bisect_left
from collections.abc import Callable, Mapping
from dataclasses import asdict, astuple, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, cast
from uuid import UUID

import numpy as np
import pyarrow as pa
from numpy.typing import NDArray

from alphalattice.capabilities.data import market_days
from alphalattice.capabilities.data.errors import DataError
from alphalattice.capabilities.domain_contracts.arrow_identity import arrow_ipc_table_change_hash
from alphalattice.capabilities.domain_contracts.bounded_memo import BoundedMemo
from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.capabilities.domain_contracts.runtime_resources import message_entries
from alphalattice.capabilities.portfolio_backtesting.active_metrics import (
    TRADING_SESSIONS_PER_YEAR,
)
from alphalattice.capabilities.portfolio_backtesting.contracts import PortfolioPerSideCostAssumption
from alphalattice.capabilities.quant.sector_history import SectorHistory
from alphalattice.control.product_host.composition.committee_materials import holdings
from alphalattice.control.product_host.composition.decision_advancement import (
    DecisionAdvancementPlan,
)
from alphalattice.control.product_host.composition.portfolio_updates import (
    TASK_KIND as PORTFOLIO_UPDATE_TASK_KIND,
)
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.limits.owner_limits import moved_since
from alphalattice.control.product_host.research_authoring.factor_inputs import (
    factor_input_paths,
    read_factor_bundle,
)
from alphalattice.control.product_host.research_authoring.timing import binding_temporal_scope
from alphalattice.control.product_host.strategies.strategy_sources import (
    NOT_KEPT,
    bound_authorities,
    installed_authority,
    read_authority,
)
from alphalattice.control.task_control.file_list import list_asked
from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
from alphalattice.control.workspace_runtime.content_store import verified_model_read_scope
from alphalattice.foundation.causal_outcomes.execution.readers import planned_local_qa_schedule
from alphalattice.foundation.data_layer.history import read_forward_record
from alphalattice.foundation.feature_engine.panels.sector_maps import (
    UNCLASSIFIED,
    named_map,
    sector_history,
    sectors_of,
)
from alphalattice.foundation.feature_engine.runtime.strategy_days import (
    LIST,
    closed_sessions,
    list_then,
    listed,
    lived_days,
    open_returns,
    sessions_held,
    workspace_manifest,
)
from alphalattice.foundation.market_data_ops.sources.sanitization import RAW_BAR_SCHEMA
from alphalattice.foundation.market_data_ops.storage import coverage
from alphalattice.foundation.market_data_ops.storage.company_sectors import (
    NOT_KEPT as SECTOR_NOT_KEPT,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.interface.local_application.activity import refusal_code, returned_status
from alphalattice.interface.local_application.failure_codes import (
    FAILURE_DETAIL_WITHHELD,
    owner_failure_code,
    public_failure,
    safe_failure_code,
)
from alphalattice.interface.local_application.limit_words import entered_under, limit_words
from alphalattice.interface.local_application.message_catalog import catalog_words
from alphalattice.interface.local_application.person_report import read_to_words
from alphalattice.interface.local_application.portfolio_research import (
    OperationCaller,
    PortfolioResearchOperationRequest,
)
from alphalattice.interface.local_application.record_report import spoken
from alphalattice.interface.local_application.web import LocalWebError
from alphalattice.interface.local_application.workbench_projection import (
    forward_holdings_view,
    portfolio_view,
)
from alphalattice.investment.alpha_research.scores.model_renewal import (
    verified_lifecycle_admissions,
)
from alphalattice.investment.portfolio_strategy_lab.application import decision_updates
from alphalattice.investment.portfolio_strategy_lab.application.contracts import (
    HELD_WEIGHT_EPSILON,
    PortfolioExecutionProgram,
)
from alphalattice.investment.portfolio_strategy_lab.application.decision_updates import (
    PortfolioUpdatePositions,
    PortfolioUpdatePublication,
    portfolio_update_positions,
)
from alphalattice.investment.portfolio_strategy_lab.application.resolution import (
    _risk_surface,
    _sector_map,
)
from alphalattice.investment.portfolio_strategy_lab.application.strategy_package import (
    FrozenStrategyPackage,
    recipe_hashes_match,
)
from alphalattice.investment.portfolio_strategy_lab.policies.installed_strategies import (
    FROZEN_RESEARCH_BOOK_RECIPES,
)
from alphalattice.investment.portfolio_strategy_lab.policies.lifecycle_research import (
    LifecyclePortfolioAuthority,
)
from alphalattice.investment.portfolio_strategy_lab.reporting.static import (
    PortfolioReportContext,
    format_book_weight,
    position_row_groups,
)
from alphalattice.investment.risk_research import front as risk_desk
from alphalattice.investment.risk_research.contracts import CausalRiskReturnSurface
from alphalattice.investment.risk_research.surfaces import decomposition
from alphalattice.investment.risk_research.surfaces.decomposition import (
    FactorIdiosyncraticRiskSurface,
)
from alphalattice.investment.risk_research.surfaces.returns import (
    CausalRiskReturnReader,
    RiskReturnArtifactStore,
    RiskReturnSurfaceError,
    listing_returns,
)
from alphalattice.kernel.identity import (
    change_xxh3_128_hex,
)
from alphalattice.oversight.chief_risk_officer.decision.book_evidence import BookSelector
from alphalattice.protocols.plugin_contract.readers import BookDay

from .research_experiments import review_requests
from .strategy_activation import position_basis

if TYPE_CHECKING:
    from alphalattice.foundation.causal_outcomes.execution.contracts import LocalQAMarketSnapshot
    from alphalattice.foundation.feature_engine.panels.closure_contracts import SectorRevisionMap
    from alphalattice.foundation.market_data_ops.sources.contracts import CorporateActionEvent
    from alphalattice.foundation.market_data_ops.sources.manifest import (
        ManifestListing,
        UniverseManifest,
    )
    from alphalattice.markets import Market


def position_rows(
    body: dict[str, object],
    *,
    holding_road: dict[str, str] | None = None,
    review: Callable[[BookSelector], dict[str, object]] | None = None,
    risk: Callable[[dict[str, object], PortfolioUpdatePositions], dict[str, Any]] | None = None,
    now: datetime | None = None,
    before: dict[str, str] | None = None,
    carried: set[str] | None = None,
) -> dict[str, object]:
    """Project dated position rows and review standing from the verified publication; `before`
    takes each listing's share before the date, printed as its share now is, and `carried` each
    one the book held then, however small its share prints."""
    raw = body.get("publication")
    if isinstance(raw, dict):
        value = PortfolioUpdatePublication.model_validate(raw)
        history = tuple(
            PortfolioUpdatePublication.model_validate(v)
            for v in cast(list[object], body.get("history", []))
        )
        positions = portfolio_update_positions(value, history)
        body["schedule"] = positions.schedule.model_dump(mode="json")
        labels = cast(dict[str, str], body["listing_labels"])
        groups: dict[str, list[dict[str, Any]]] = position_row_groups(
            positions,
            labels,
            basis=position_basis(positions.basis, positions.schedule.entry_open_at, now),
            unpriced=value.unpriced_holdings,
            left=value.left_holdings,
        )
        session = (
            positions.schedule.formation_session
            if positions.basis == "CONDITIONAL_ESTIMATE"
            else positions.schedule.entry_session
        )
        reference = {
            "unit": "bps",
            "prior_session": session.isoformat() if positions.preceding is not None else None,
        }
        rows = groups["position_rows"] + groups["exit_rows"]
        for row in rows:
            row["change_reference"] = reference
        if before is not None and positions.preceding is not None:
            shares = (format_book_weight(share, precision=2) for share in positions.preceding)
            before.update(zip(labels.values(), shares, strict=True))
            for item in value.left_holdings:  # gone before the date's comparison began
                before[labels[item.listing_id]] = format_book_weight(item.weight, precision=2)
        if carried is not None and positions.preceding is not None:
            weights = zip(labels.values(), positions.preceding, strict=True)
            carried.update(name for name, weight in weights if weight > HELD_WEIGHT_EPSILON)
        body.update(groups)
        body["summary"] = position_summary(positions, labels, rows)
        if (day := value.provisional_session) is not None:
            words = catalog_words()["report.provisional"]["en"].format(date=day)
            body["provisional_data"] = {"session": day.isoformat(), "words": words}
        limits = (raw.get("pending_proposal") or {}).get("limits")
        if met := limit_words(limits, labels, "en"):
            body["limits_met"] = met
        entered = entered_under(raw)
        if entered and (met := limit_words(entered["limits"], labels, "en")):
            body["limits_met_at_entry"] = {"session": entered["session"], "met": met}
        if moved := moved_since(raw.get("pending_proposal"), "en"):
            body["limits_moved"] = moved
        body["review_selector"] = {
            "update_task_id": body["task_id"],
            "update_publication_hash": value.review_name,
            "position_basis": positions.basis,
        }
        if not body.get("publication_is_previous"):  # else this Task has none to review yet
            body["next_requests"] = (
                {"review": holding_road}
                if holding_road is not None
                else {
                    **cast(dict[str, object], body.get("next_requests") or {}),
                    **review_requests(
                        cast(dict[str, str], body["review_selector"]),
                        cast(str | None, body.get("strategy_package_id")),
                    ),
                }
            )
        if risk is not None:
            # Report-only date Risk.
            body["date_risk"] = risk(body, positions)
        if review is not None and holding_road is None:
            try:
                standing = review(
                    BookSelector(
                        update_task_id=UUID(str(body["task_id"])),
                        update_publication_hash=value.review_name,
                        position_basis=positions.basis,
                    ),
                )
            except Exception as error:
                # Broken review lineage cannot hide sealed positions.
                standing = {
                    "status": "UNREADABLE",
                    "detail": "Review standing unreadable.",
                    "failure_code": public_failure(error, "evidence_review.standing_unreadable"),
                }
            body["review_standing"] = standing
            if isinstance(read_to := standing.get("evidence_as_of"), str):
                words = read_to_words(datetime.fromisoformat(read_to), spoken())
                lapsed = standing.get("lapsed")
                body["filings_read_to"] = f"{lapsed}. {words}" if lapsed else words
            later = cast(dict[str, object], standing.get("next_requests") or {}).get("review")
            if later is not None:
                cast(dict[str, object], body["next_requests"])["published_review"] = later
    return body


def position_summary(
    positions: PortfolioUpdatePositions, labels: Mapping[str, str], rows: list[dict[str, Any]]
) -> dict[str, object]:
    """Summarize exact current weights using the already formatted position rows.

    Exited positions stay in the full table; tiny positive holdings still count, and the held
    weight sums their exact weights before it is written as the rows write theirs. Ranking
    precedes display rounding, with ties in the canonical listing order.
    """
    by_listing = {row["listing_id"]: row for row in rows}
    held = sorted(
        (
            (weight, listing)
            for weight, listing in zip(positions.weights, labels, strict=True)
            if weight > 0
        ),
        key=lambda item: -item[0],
    )
    return {
        "position_basis": positions.basis,
        "positions_count": len(held),
        "held_weight": format_book_weight(sum(weight for weight, _ in held), precision=2),
        "top_holdings": [by_listing[listing] for _, listing in held[:5]],
    }


def installed_source(
    workspace: Path, manifest: ResearchWorkspaceManifest, expected: str
) -> LifecyclePortfolioAuthority | None:
    """A strategy's lifecycle authority, which names the research input it was built on.

    Args:
        workspace: The Host's workspace.
        manifest: Its research workspace manifest.
        expected: The authority the book names.

    Returns:
        The authority, or None when none is kept or can be read.
    """
    try:
        installed = installed_authority(workspace, manifest, expected)
    except (ValueError, OSError, KeyError):
        return None
    return None if installed is None else installed[1]


class DatedSource(NamedTuple):
    """What a dated book was made from."""

    asked: Mapping[str, Any] | None
    """What its file was asked for the day; None for a trained strategy's."""
    authority: tuple[Path, LifecyclePortfolioAuthority] | None
    """The research input its strategy was trained on, with where it stands; None for a file's."""


def dated_source(
    workspace: Path, manifest: ResearchWorkspaceManifest, readback: Mapping[str, Any]
) -> DatedSource:
    """What the book of one update was made from, by its own record: another strategy may be
    installed since, or this one no longer.

    Args:
        workspace: The Host's workspace.
        manifest: Its research workspace manifest.
        readback: The update as it is read back, with its `source_authority_hash`.

    Raises:
        ValueError: `portfolio_application.saved_source_not_installed`: the workspace no longer
            keeps it. No other strategy's stands in for it.
    """
    if (source := readback["source_authority_hash"]) is None:
        return DatedSource(_file_asked(readback), None)
    if (found := installed_authority(workspace, manifest, source)) is None:
        raise ValueError(NOT_KEPT)
    return DatedSource(None, found)


def listing_symbols(workspace: Path) -> dict[str, str]:
    """The symbol of every listing a book here can hold, by listing id, from the universes the
    product itself resolves.

    The review joins a book on `listing_id`, and that id is the universe's, not a ticker: two
    strategies may mean two listings by one ticker, and each keeps its own.

    A trained strategy's come from the Sector map its own composition resolves, rather than a
    restated universe; every strategy installed is here, since a review may be of any. One whose
    record cannot be read leaves its listings out, for the review to name as unmapped.

    A strategy file's book stands on no such map: its listings are those of the workspace's own
    list, with the names that left it, which a book holds until its last part of them is sold. A
    listing both name goes by the list's own symbol for it.
    """
    manifest = read_research_workspace_manifest(workspace)
    files = any(row.runs is not None for row in manifest.decision_updates or ())
    trained = {} if manifest.runs_files_alone else _trained_symbols(workspace, manifest)
    if not files:
        return trained
    market = MarketDataRepository(workspace)
    mine = market.current_quality_filtered_research_manifest(market_profile_id=LIST)
    if mine is None:
        raise ValueError("portfolio_update.checkpoint_listing_authority_mismatch")
    ever = {listing: name for name, listing in coverage.every_listing(market, mine.profile).items()}
    return trained | ever | {each.listing_id: each.provider_symbol for each in mine.listings}


def _trained_symbols(workspace: Path, manifest: ResearchWorkspaceManifest) -> dict[str, str]:
    """The symbols of the listings each installed strategy was trained on."""
    if not (bound := bound_authorities(workspace, manifest)):
        root = workspace / "runtime" / "artifacts"
        surface = _risk_surface(root)
        revision = surface.epoch.universe_manifest_revision
        return _symbols(_sector_map(root, manifest_revision=revision))
    found: dict[str, str] = {}
    refused: Exception | None = None
    for path in bound:
        try:
            root, authority = read_authority(path)
            surface = RiskReturnArtifactStore(root).load_manifest(
                authority.risk_return_surface_hash
            )
            classification = named_map(workspace, authority.sector_map_hash, root=root)
            if (
                surface.surface_hash != authority.risk_return_surface_hash
                or classification.manifest_revision != surface.epoch.universe_manifest_revision
            ):
                raise ValueError("portfolio_application.saved_source_binding_mismatch")
        except (ValueError, OSError) as error:
            refused = refused or error
            continue
        found = _symbols(classification) | found
    if refused is not None and not found:
        raise refused
    return found


def _symbols(classification: SectorRevisionMap) -> dict[str, str]:
    return {entry.listing_id: entry.provider_symbol for entry in classification.entries}


def installed_temporal_statements(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    start: date,
    end: date,
    *,
    authority_hash: str,
) -> tuple[str, ...]:
    """What a trained strategy's book can claim about time, from its own research input.

    Args:
        workspace: The Host's workspace.
        manifest: Its research workspace manifest.
        start: The book's first session.
        end: Its last.
        authority_hash: The authority the book names.

    Returns:
        The statements, none when its Panel is not kept; that its input is not, where it is gone.
    """
    if (source := installed_source(workspace, manifest, authority_hash)) is None:
        return (message_entries()["portfolio_results.saved_source_not_kept"]["words"]["en"],)
    scope = binding_temporal_scope(
        workspace, str(source.input_binding_hash), window_start=start, window_end=end
    )
    return tuple(scope.get("statements", ())) if scope.get("status") == "RECORDED" else ()


def saved_portfolio_context(
    *,
    workspace: Path,
    packages: Mapping[str, FrozenStrategyPackage],
    manifest: ResearchWorkspaceManifest,
    program: PortfolioExecutionProgram,
    session: date,
) -> dict[str, Any]:
    """Unknown/missing historical sources stay explicit; never consult current data."""
    package = packages.get(program.strategy_package_hash or "")
    context: dict[str, Any] = {
        "strategy": None if package is None else package.model_dump(mode="json"),
        "source": {
            "status": "SOURCE_CONTEXT_NOT_AVAILABLE",
            "authority_hash": program.alpha_evidence_manifest_hash,
        },
        "sectors": {"status": "UNAVAILABLE", "by_listing": {}},
        "listing_labels": {},
    }
    recipe = next(
        (
            r
            for r in FROZEN_RESEARCH_BOOK_RECIPES
            if recipe_hashes_match(r.recipe_hash, program.policy_recipe_hash)
        ),
        None,
    )
    if recipe is not None:
        context["book_policy"] = {
            "policy_recipe_hash": recipe.recipe_hash,
            "configuration": "PACKAGE_FROZEN",
            "sleeve_notional": "PRESERVE_DRIFTED_SLEEVE_NOTIONAL",
            "initial_staging": "ALL_SLEEVES",
            "review_phase": recipe.review_phase,
            "aggregate_cap_start_formation": recipe.aggregate_cap_start_formation,
            "sizing_activation_formation": recipe.sizing_activation_formation,
            "notice": (
                "This exact frozen recipe governs the book; "
                "legacy generic report labels do not redefine it."
            ),
        }
    try:
        installed = installed_authority(workspace, manifest, program.alpha_evidence_manifest_hash)
        if installed is None:
            return context
        root, authority = installed
        if (
            authority.sector_map_hash != program.sector_map_hash
            or session not in authority.formation_sessions
        ):
            raise ValueError("portfolio_application.saved_source_binding_mismatch")
        row = authority.formation_sessions.index(session)
        context["source"] = {
            "status": "BOUND_SOURCE_METADATA",
            "authority_hash": authority.authority_hash,
            "input_binding_hash": authority.input_binding_hash,
            "input_id": next(
                (
                    v.input_id
                    for v in manifest.experiment_inputs or ()
                    if v.binding_hash == authority.input_binding_hash
                ),
                None,
            ),
            "input_end": None
            if authority.qa_outcome is None
            else authority.qa_outcome.through.isoformat(),
            "alpha_tasks": [
                {
                    **v.model_dump(mode="json", exclude={"formation_sessions"}),
                    "target_recipe": next(
                        c.target_recipe
                        for c in package.component_plan
                        if c.component_id == v.component_id
                    ),
                    "allocation_basis_points": next(
                        c.allocation_basis_points
                        for c in package.component_plan
                        if c.component_id == v.component_id
                    ),
                }
                for v in authority.components
                if package is not None and v.component_id in package.component_ids
            ],
            "unavailable_return_policy": authority.unavailable_return_policy,
            "data_exclusion_count": len(authority.data_exclusions),
            "source_listing_count": len(authority.ordered_listing_ids),
        }
        context["temporal_scope"] = binding_temporal_scope(
            workspace,
            authority.input_binding_hash,
            window_start=authority.formation_sessions[0],
            window_end=session,
        )
        context["position_clock"] = {
            "formation_session": session.isoformat(),
            "decision_phase": "CLOSE_T",
            "entry_session": authority.entry_sessions[row].isoformat(),
            "execution_phase": "OPEN_T_PLUS_1",
            "holding_end_session": authority.holding_end_sessions[row].isoformat(),
            "state_transition_binding_hash": authority.transition.binding_hash,
        }
        context["sectors"], context["listing_labels"] = saved_sector_context(
            workspace, root, program.sector_map_hash, session
        )
    except (ValueError, OSError, KeyError) as error:
        context["source"] = {
            **context["source"],
            "status": "SOURCE_CONTEXT_UNAVAILABLE",
            "reason": str(error),
        }
    return context


def saved_portfolio_sectors(
    *,
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    program: PortfolioExecutionProgram,
    session: date,
) -> dict[str, Any]:
    """Read the book's sealed Sector history at a forward formation, never current labels.

    A forward formation need not occur in the original historical return window. Its
    classification still names the book's exact retained Sector revision and dated history.
    Missing or mismatched sources remain explicitly unavailable.
    """
    try:
        installed = installed_authority(workspace, manifest, program.alpha_evidence_manifest_hash)
        if installed is None:
            return {"status": "UNAVAILABLE", "by_listing": {}}
        root, authority = installed
        if authority.sector_map_hash != program.sector_map_hash:
            raise ValueError("portfolio_application.saved_source_binding_mismatch")
        sectors, _ = saved_sector_context(workspace, root, program.sector_map_hash, session)
        return sectors
    except (ValueError, OSError, KeyError) as error:
        return {"status": "UNAVAILABLE", "reason": str(error), "by_listing": {}}


def saved_sector_context(
    workspace: Path, artifact_root: Path, sector_map_hash: str, session: date
) -> tuple[dict[str, Any], dict[str, str]]:
    """One sealed classification reader shared by historical and forward positions."""
    sector = named_map(workspace, sector_map_hash, root=artifact_root)
    return (
        {
            "status": "BOOK_EXECUTION",
            "sector_revision": sector.sector_revision,
            "coverage_hash": sector.map_hash,
            "formation_session": session.isoformat(),
            "by_listing": sector_history(workspace, sector.sector_revision).at(session),
        },
        {value.listing_id: value.provider_symbol for value in sector.entries},
    )


def portfolio_report_context(
    *,
    workspace: Path,
    packages: Mapping[str, FrozenStrategyPackage],
    manifest: ResearchWorkspaceManifest,
    program: PortfolioExecutionProgram,
    session: date,
) -> PortfolioReportContext:
    """The static report consumes the same bound policy/names as dated CLI/Web readback."""
    context = saved_portfolio_context(
        workspace=workspace, packages=packages, manifest=manifest, program=program, session=session
    )
    return PortfolioReportContext(
        program_hash=program.program_hash,
        book_policy=context.get("book_policy", {}),
        listing_labels=context["listing_labels"],
    )


def forward_update_read_requests(
    operations: Any,
    *,
    source_book_task_id: UUID,
    strategy_package_id: str,
    update_task_id: UUID | None = None,
) -> tuple[PortfolioResearchOperationRequest, ...]:
    """Select the latest retained task of each update kind for this exact source book, or the
    one update named.

    Args:
        operations: The installed operation owners and their shared task registry.
        source_book_task_id: Historical book selected by the page.
        strategy_package_id: Package the selected historical result recorded.
        update_task_id: The update whose day is read; every kind's latest when None.

    Returns:
        Exact task readbacks whose verified checkpoint names this book and package.
    """
    if operations.updates is None:
        return ()
    book_of = operations.updates.store.load_decision_checkpoint
    bound = [
        book_of(row.checkpoint_hash)
        for row in operations.updates.manifest.decision_updates or ()
        if row.strategy_package_id == strategy_package_id and row.runs is None
    ]
    account = next((b for b in bound if b.book_task_id == source_book_task_id), None)
    result: list[PortfolioResearchOperationRequest] = []
    tasks = tuple(reversed(operations.workspace_session.task_control_registry.tasks()))
    for operation, owner, kind in (
        (
            "RESEARCH_UPDATE_READBACK",
            operations.research_updates,
            None if operations.research_updates is None else operations.research_updates.task_kind,
        ),
        ("PORTFOLIO_UPDATE_READBACK", operations.updates, PORTFOLIO_UPDATE_TASK_KIND),
    ):
        if owner is None:
            continue
        for task in tasks:
            if task.task_kind != kind or update_task_id not in (None, task.task_id):
                continue
            plan = owner._plan_of(task, current=False)
            package = (
                plan.package_id
                if isinstance(plan, DecisionAdvancementPlan)
                else plan.strategy_package_id
            )
            if package != strategy_package_id:
                continue
            if isinstance(plan, DecisionAdvancementPlan) and plan.file_hash is not None:
                continue  # a file runs from its judge's book, never a study's
            checkpoint = book_of(plan.checkpoint_hash)
            if (
                checkpoint.book_task_id == source_book_task_id
                and checkpoint.package.strategy_id == strategy_package_id
                # a day from before the book was put to work again is read by its own name alone
                and (
                    update_task_id is not None
                    or account is None
                    or account.history_hash == checkpoint.history_hash
                )
            ):
                result.append(
                    PortfolioResearchOperationRequest(
                        operation=cast(
                            Literal["RESEARCH_UPDATE_READBACK", "PORTFOLIO_UPDATE_READBACK"],
                            operation,
                        ),
                        task_id=task.task_id,
                        strategy_package_id=strategy_package_id,
                    )
                )
                break
    return tuple(result)


@verified_model_read_scope()
@verified_lifecycle_admissions()
def read_portfolio(
    operations: Any,
    request: PortfolioResearchOperationRequest,
    *,
    caller: OperationCaller = "HUMAN",
    update_task_id: UUID | None = None,
    update_publication_hash: str | None = None,
) -> dict[str, Any]:
    """Read one exact book and its retained Forward publications for any local consumer.

    Args:
        operations: The installed read owners and workspace session.
        request: Exact book, optional saved session and Forward selection.
        caller: The foreground or service caller performing this read.
        update_task_id: The update whose day the Forward reading stands at; the latest when None.
        update_publication_hash: An exact publication from the named update.

    Returns:
        The verified book projection or its owner's refusal.
    """

    def execute(request: PortfolioResearchOperationRequest) -> dict[str, Any]:
        body = (
            operations.execute(request)
            if caller == "HUMAN"
            else operations.execute(request, caller=caller)
        )
        if caller == "SERVICE_AUTOMATION" and (returned_status(body) or "").startswith("REFUSED"):
            # A background refusal must not complete a successful warming cycle,
            # including one from a nested retained update readback.
            raise LocalWebError(safe_failure_code(refusal_code(body)) or FAILURE_DETAIL_WITHHELD)
        return cast(dict[str, Any], body)

    performance = request.performance
    scope = request.portfolio_scope
    if scope is not None and (scope != "holdings" or performance == "latest"):
        raise LocalWebError("local_web.query_parameter_invalid:scope")

    def with_forward_performance(view: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        # A historical date selection changes only its saved positions. The client
        # keeps the same exact book's previously read rolling report; a full refresh
        # still verifies new daily publications and updates the report.
        if scope == "holdings":
            return view
        if body.get("reading_kind") != "INSTALLED_RESULT":
            if performance != "latest":
                return view
            return {
                **view,
                "forward_performance": {"status": "NO_INSTALLED_STRATEGY", "available": False},
                "forward_holdings": {"status": "NO_INSTALLED_STRATEGY", "available": False},
            }
        package = cast(dict[str, str], body["spec"])["strategy_package_id"]
        updates: list[dict[str, Any]]
        if update_publication_hash is not None:
            assert update_task_id is not None
            updates = [
                operations._read_review_update(
                    update_task_id, update_publication_hash, proved=False
                )
            ]
        else:
            updates = [
                execute(request)
                for request in forward_update_read_requests(
                    operations,
                    source_book_task_id=task_id,
                    strategy_package_id=package,
                    update_task_id=update_task_id,
                )
            ]
        if update_task_id is not None and updates:
            status = returned_status(updates[0]) or ""
            if status.startswith("REFUSED"):  # an unreadable day is no day without positions
                return updates[0]
        realized = [
            cast(dict[str, Any], update["realized_performance"])
            for update in updates
            if update.get("strategy_package_id") == package
            and isinstance(update.get("realized_performance"), dict)
            and cast(dict[str, Any], update["realized_performance"]).get("source_book_task_id")
            == str(task_id)
        ]
        if not realized:
            if performance != "latest":
                return view
            return {
                **view,
                "forward_performance": {
                    "status": "NO_REALIZED_FORWARD_PUBLICATION",
                    "available": False,
                },
                "forward_holdings": {
                    "status": "NO_RECORDED_FORWARD_HOLDINGS",
                    "available": False,
                },
            }
        latest = max(
            realized,
            key=lambda row: (
                row["observed_through"],
                row["published_at"],
                row["publication_hash"],
            ),
        )
        # The book's exact quoted cost selects an already sealed return lane.
        # A quote outside the two recorded lanes remains explicitly unavailable.

        cost = PortfolioPerSideCostAssumption.from_bps_per_side(
            cast(dict[str, str], body["spec"])["cost_bps_per_side"]
        )
        lane = str(cost.cost_bps_per_side.normalize())
        selected = latest["cost_lanes"].get(lane)
        update = next(row for row in updates if row.get("realized_performance") == latest)
        from alphalattice.control.product_host.composition.rolling_portfolio_report import (
            read_rolling_report,
        )

        assert operations.application is not None and operations.updates is not None
        publication = operations.updates.store.content.load_model(
            category="decision-updates",
            content_hash=update["publication"]["content_hash"],
            model=decision_updates.PortfolioUpdatePublication,
            identity_field="content_hash",
        )
        checkpoint = operations.updates.store.load_decision_checkpoint(
            publication.input_checkpoint_hash or publication.checkpoint_hash
        )
        history = tuple(
            operations.updates.store.content.load_model(
                category="decision-updates",
                content_hash=row["content_hash"],
                model=decision_updates.PortfolioUpdatePublication,
                identity_field="content_hash",
            )
            for row in update["history"]
        )
        assert manifest is not None
        program = operations.application.ledger.load_program(manifest.program_hash)
        sectors = saved_portfolio_sectors(
            workspace=operations.application.workspace,
            manifest=operations.workspace_manifest,
            program=program,
            session=publication.pending_proposal.schedule.formation_session
            if publication.pending_proposal is not None
            else publication.book.schedule.formation_session,
        )
        rolling = read_rolling_report(
            application=operations.application, checkpoint=checkpoint, publications=history
        )
        # Benchmark values exist only for the base report's own recorded axis.
        # A new daily result never manufactures a benchmark observation.
        base_rows = {row["date"]: row for row in view.get("series", [])}
        for row in cast(list[dict[str, Any]], rolling["curve"]):
            base = base_rows.get(row["formation_session"], {})
            row["benchmark"] = base.get("benchmark")
            row["benchmarkDaily"] = base.get("benchmarkDaily")
        context_fields = ("date_risk", "review_selector", "review_standing", "committee_context")
        view = {
            **view,
            "rolling_performance": rolling,
            "forward_holdings": {
                **forward_holdings_view(
                    checkpoint=checkpoint,
                    publication=publication,
                    history=history,
                    source_book_task_id=str(task_id),
                    strategy_package_id=package,
                    reading_task_id=update["task_id"],
                    publication_is_previous=update.get("publication_is_previous", False),
                    sectors=sectors,
                ),
                "reading_publication_hash": publication.review_name,
                **{key: update[key] for key in context_fields if key in update},
            },
        }
        if performance != "latest":
            return view
        return {
            **view,
            "forward_performance": (
                {
                    "status": "RECORDED_REALIZED_FORWARD_WINDOW",
                    "available": True,
                    "reading_task_id": update["task_id"],
                    "publication_is_previous": update.get("publication_is_previous", False),
                    **selected,
                }
                if selected is not None
                else {
                    "status": "COST_LANE_NOT_RECORDED",
                    "available": False,
                    "cost_bps_per_side": lane,
                }
            ),
        }

    assert request.task_id is not None
    task_id = request.task_id
    task = str(task_id)
    manifest = (
        operations.application.pipeline.find_for_task(task_id)
        if operations.application is not None
        else None
    )
    if manifest is not None:
        selected = request.portfolio_session
        if selected is None:
            # The exact result's recorded report end, never today's date or
            # a newest result. The manifest's verified report supplies its
            # end, so the complete REPORT is requested only once.
            assert operations.application is not None
            saved = operations.application.ledger.load_report(manifest.report_hash)
            selected = saved.window_guard.selected_end.isoformat()
        body = execute(
            PortfolioResearchOperationRequest(
                operation="REPORT",
                result_hash=manifest.result_hash,
                portfolio_session=selected,
            )
        )
        if body.get("status") == "REFUSED":
            return body
        if body.get("originating_task_id") != task:
            raise LocalWebError("portfolio_application.result_readback_mismatch")
        return with_forward_performance(portfolio_view(body), body)
    body = execute(
        PortfolioResearchOperationRequest(
            operation="EXPERIMENT_READBACK",
            task_id=task_id,
            portfolio_session=request.portfolio_session,
        )
    )
    if body.get("status") == "REFUSED":
        return body
    return with_forward_performance(
        portfolio_view(body, sectors=book_sectors(operations.workspace_session.workspace, body)),
        body,
    )


def historical_view(answer: Mapping[str, Any]) -> dict[str, Any]:
    """An answer read with the latest performance as one that asked for none has it: without that
    performance, and without forward holdings where no record holds any."""
    forward = answer.get("forward_holdings")
    added = {"forward_performance"}
    if forward is not None and not forward["available"]:
        added.add("forward_holdings")
    return {name: value for name, value in answer.items() if name not in added}


_SECTOR_CACHE: BoundedMemo[tuple[str, ...], dict[str, Any]] = BoundedMemo()


def configure_projection_memos(*, capacity: int | None = None) -> None:
    """Set retained entries per pure Portfolio projection, or use the machine-derived default."""
    global _SECTOR_CACHE, _DATE_RISK
    _SECTOR_CACHE = BoundedMemo(capacity=capacity)
    _DATE_RISK = BoundedMemo(capacity=capacity)


def book_sectors(workspace: Path, body: Mapping[str, Any]) -> dict[str, Any]:
    """The sector each listing of a saved book was classified with by the book's own execution.

    Resolved exactly as the Portfolio handoff resolved it when the book ran: the sealed
    research input's own source workspace, its universe manifest at the book's revision, the
    Panel manifest of the book's snapshot, and the Feature state's Sector classification for
    the book's listing axis, as it stood at the session shown. A sealed input never changes,
    so the answer is kept per book source and session.
    Absent, with the owner's reason, when any hop fails; nothing is guessed.
    """
    source = body.get("portfolio_source") or {}
    binding, snapshot = source.get("input_binding_hash"), source.get("panel_snapshot_hash")
    revision, listings = source.get("universe_revision"), source.get("ordered_listing_ids")
    if not all(isinstance(v, str) for v in (binding, snapshot, revision)) or not isinstance(
        listings, list
    ):
        return {
            "status": "UNAVAILABLE",
            "reason": "workbench.portfolio_source_incomplete",
            "by_listing": {},
        }
    shown = (body.get("position") or {}).get("session")
    canonical = json.dumps(
        [
            binding,
            snapshot,
            revision,
            shown if isinstance(shown, str) else None,
            [str(value) for value in listings],
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    key = (change_xxh3_128_hex(canonical.encode("utf-8")), canonical)
    try:
        # A sealed identity may be the same in two workspaces; each must still have its bytes.
        read_factor_bundle(workspace, str(binding))
        cached = _SECTOR_CACHE.get(key)
        if cached is not None:
            return cached
        source_workspace, artifact_root = factor_input_paths(workspace, str(binding))
        manifest = MarketDataRepository(source_workspace).load_universe_manifest_revision(
            str(revision)
        )
        resolver = ArtifactResolver(artifact_root)
        panel_manifest = resolver.load_feature_panel_manifest(
            resolver.feature_panel_manifest_uri(str(snapshot))
        )
        from ..research_authoring.execution import _sector_by_listing_id  # lazy: execution

        labels, coverage_hash = _sector_by_listing_id(
            workspace=source_workspace,
            market_profile_id=manifest.profile.market_profile_id,
            panel_manifest=panel_manifest,
            listing_ids=tuple(str(v) for v in listings),
        )
    except Exception as error:
        reason = owner_failure_code(error)
        if reason is None and not isinstance(error, (ValueError, OSError, KeyError, TypeError)):
            raise
        reason = reason or "workbench.book_sectors_unavailable"
        return {"status": "UNAVAILABLE", "reason": reason, "by_listing": {}}
    value = {
        "status": "BOOK_EXECUTION",
        "sector_revision": str(
            (panel_manifest.get("safe_summary") or {}).get("lineage", {}).get("sector_revision")
            or ""
        ),
        "coverage_hash": coverage_hash,
        "by_listing": (
            labels.at(date.fromisoformat(shown)) if isinstance(shown, str) else dict(labels)
        ),
    }
    _SECTOR_CACHE[key] = value
    return value


_DATE_RISK: BoundedMemo[tuple[str, ...], _WorkedOut | dict[str, Any]] = BoundedMemo()
"""What each book's Risk came to, or why it could not be worked out, bound to its authority, recipe
and positions and to the market data its later returns follow from, as that was read."""


def date_risk(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    updates: Any,
    readback: Mapping[str, Any],
    positions: PortfolioUpdatePositions,
) -> dict[str, Any]:
    """A research update's positions' predicted Risk under the installed recipe, report only.

    The book's own return surface, carried in memory to the positions' formation session by
    returns derived from the workspace's market data for the sessions since it ends; a name
    without them is uncovered. Where none derive, the Risk stands at the first session that
    surface serves, dated, with the sessions before the positions. A strategy file's book, where
    no strategy is installed, reads the workspace's own list. Where nothing fits, NOT_EVALUATED
    names why. A file on a list of its own is measured on that list, and on the workspace's beside
    it where both are of one market, since a list of its own may be too short for the model:
    `measured_on` names those it was. Nothing is written.
    """
    try:
        return _evaluated(workspace, manifest, updates, readback, positions)
    except (ValueError, OSError, KeyError, IndexError, RuntimeError) as error:
        return _unevaluated(safe_failure_code(str(error)) or "risk_research.date_risk_unavailable")


def book_day(operations: Any, task: UUID, publication_hash: str | None = None) -> BookDay:
    """A dated update's published book beside the model of its day, for a service that weighs it.

    Args:
        operations: The Host's read owners.
        task: The update's Task.
        publication_hash: The specific publication to read, if one was named.

    Raises:
        ValueError: The update holds no published positions, or no model fits them; its code says
            which.
    """
    if operations.research_updates is None:
        raise ValueError("research_update.not_installed")
    body = operations._advancement_readback(task, publication_hash=publication_hash)
    if not isinstance(raw := body.get("publication"), dict):
        raise ValueError(refusal_code(body) or "risk_research.positions_not_published")
    earlier = tuple(PortfolioUpdatePublication.model_validate(v) for v in body.get("history", ()))
    publication = PortfolioUpdatePublication.model_validate(raw)
    positions = portfolio_update_positions(publication, earlier)
    workspace, manifest = operations.workspace_session.workspace, operations.manifests.current
    book = _dated_book(workspace, manifest, operations.research_updates, body, positions).book()
    if isinstance(book, dict):
        raise ValueError(str(book["reason"]))
    model, sectors = book.model(), book.sectors.at(book.formation)
    # the model may stand at an earlier day than the book was chosen on
    decided = positions.schedule.formation_session
    names, known_us = list_of_book(workspace, body, publication, decided)
    return BookDay(
        formation=book.formation,
        entry=positions.schedule.entry_session,
        listings=book.listings,
        listed=names,
        known_us=known_us,
        weights=book.weights,
        names=body["listing_labels"],
        sectors={one: "" if of == UNCLASSIFIED else of for one, of in sectors.items()},
        uncovered=book.uncovered,
        covered=book.covered,
        model=model,
        variances=model.per_name_variance(),
        study_task=(body.get("realized_performance") or {}).get("source_book_task_id"),
        decided=decided,
        factors=factors_of_book(operations.research_updates, body),
        both_lists=book.both_lists,
    )


def factors_of_book(updates: Any, readback: Mapping[str, Any]) -> str | None:
    """The catalog of the factors a dated book was last chosen with, by its hash: the one the
    update that made that choice began with; None where no update kept here made it."""
    if (chosen := _last_decided(readback)) is None:
        return None
    if (made := updates.publication_task(chosen["content_hash"])) is None:
        return None
    plan = updates.session.task_control_registry.task(made).input.payload["plan"]
    catalog: str = plan["data_plan"]["binding"]["feature_catalog_hash"]
    return catalog


def list_of_book(
    workspace: Path,
    readback: Mapping[str, Any],
    publication: PortfolioUpdatePublication,
    day: date,
) -> tuple[tuple[str, ...], int | None]:
    """Who was on the list a dated book was last chosen from, by its own sealed record, and the
    moment `day` is read at for it, None where the record holds none: a file's are the names of the
    list it names, a model's those it scored. Nobody where the update holds no choice."""
    if (chosen := _last_asked(readback)) is None:
        return (), None
    if chosen.get("kind") == "FileDayAnswer":
        formed, asked_us = date.fromisoformat(chosen["formation_session"]), int(chosen["known_us"])
        return cast(
            tuple[tuple[str, ...], int],
            list_then(workspace, formed, now_us=asked_us, of=list_asked(chosen)),
        )
    scored = {
        listing
        for part in chosen.get("components") or (chosen,)
        for listing, score, eligible in zip(
            part["ordered_listing_ids"], part["scores"], part["decision_eligible"], strict=True
        )
        if eligible and score is not None
    }
    recorded = (read_forward_record() or {}).get("records", ())
    own = [
        [one for one in chain["days"] if one["publication"] == publication.content_hash]
        for chain in recorded
    ]
    booked = lived_days({"records": [{"days": days} for days in own]})
    return tuple(sorted(scored)), booked.get(day)


def _unevaluated(reason: str, covered: float = 0.0) -> dict[str, Any]:
    return {"risk_status": "NOT_EVALUATED", "reason": reason, "covered_weight": covered}


def _risk_session_gap(start: date, through: date, of: Market | None) -> int:
    if of is not None:
        return len(market_days.sessions(of, start + timedelta(days=1), through))
    return sum(
        start < point.formation_session <= through
        for point in planned_local_qa_schedule(start, through)
    )


@dataclass(frozen=True, slots=True)
class _Later:
    """The market data a surface's later returns are derived from, as it was read."""

    universe: UniverseManifest
    scope: tuple[ManifestListing, ...]
    sessions: tuple[date, ...]
    sources: Mapping[str, tuple[pa.Table, tuple[CorporateActionEvent, ...]]]

    def content(self) -> list[object]:
        """Everything the returns follow from, by its value: the bars by their change hash."""
        read = [self.sources[listing.listing_id] for listing in self.scope]
        return [
            self.universe.revision_sha256,
            [[listing.listing_id, listing.symbol] for listing in self.scope],
            arrow_ipc_table_change_hash(pa.concat_tables([bars for bars, _actions in read])),
            [[str(part) for part in astuple(action)] for _bars, held in read for action in held],
        ]


@dataclass(frozen=True, slots=True)
class _DatedBook:
    """A dated book on the listing axis of its day's model, and how that model is asked for."""

    formation: date
    listings: tuple[str, ...]
    weights: NDArray[np.float64]
    uncovered: Mapping[str, float]
    covered: float
    source: str
    bound: tuple[object, ...]
    """The authority and the recipe the model answers for, and the returns it is fitted on with
    their sessions where nothing else names them."""
    sectors: SectorHistory
    model: Callable[[], FactorIdiosyncraticRiskSurface]
    both_lists: bool = False
    """Whether the list a file names and the workspace's own are both in the listings."""


@dataclass(frozen=True, slots=True)
class _DatedSources:
    """A dated book by what was read for it, and how it is worked out from that."""

    bound: tuple[object, ...]
    """All that the book and its Risk follow from, by value."""
    book: Callable[[], _DatedBook | dict[str, Any]]


def _dated_book(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    updates: Any,
    readback: Mapping[str, Any],
    positions: PortfolioUpdatePositions,
) -> _DatedSources:
    """What the book is worked out from beside its day's model, or the answer that says why no
    model fits it."""
    session = positions.schedule.formation_session
    # A file's book is weighed on the workspace's own list, whatever is installed beside it.
    try:
        installed = dated_source(workspace, manifest, readback).authority
    except ValueError as error:
        if str(error) != NOT_KEPT:
            raise
        raise ValueError("risk_research.installed_risk_surface_absent") from error
    if installed is None:
        listed = _listed_book(workspace, readback, positions)
        given = (
            (listed["reason"], listed["covered_weight"])
            if isinstance(listed, dict)
            else (*listed.bound, listed.listings, listed.weights.tolist(), listed.source)
        )
        return _DatedSources((positions.position_hash, session, *given), lambda: listed)
    root, authority = installed
    surface = RiskReturnArtifactStore(root).load_manifest(authority.risk_return_surface_hash)
    reader = CausalRiskReturnReader(root)
    sessions = reader.available_sessions(surface)
    classification = named_map(workspace, authority.sector_map_hash, root=root)
    classified = {entry.listing_id for entry in classification.entries}
    listings = tuple(v for v in surface.epoch.ordered_listing_ids if v in classified)
    calendar = (
        [p.formation_session for p in planned_local_qa_schedule(sessions[-1], session)]
        if session > sessions[-1]
        else [session]
    )
    gap = tuple(v for v in calendar if sessions[-1] < v < session)
    issued = _issued_market(updates, readback) if gap else None
    later = (
        None
        if issued is None
        else _later_market(workspace, surface, listings, (sessions[-1], *gap), issued)
    )
    held = dict(zip(readback["listing_labels"], positions.weights, strict=True))
    recipe_hash, required = risk_desk.day_model()
    bound = (authority.authority_hash, recipe_hash)

    def book() -> _DatedBook | dict[str, Any]:
        carried = (np.empty((0, len(listings))), []) if not gap else _carried(later, listings)
        formation, (forward, hashes) = (
            (session, carried) if carried else (calendar[1], (np.empty((0, len(listings))), []))
        )
        missing = {v for v, row in zip(listings, forward.T, strict=True) if np.isnan(row).any()}
        total = sum(abs(w) for w in held.values())
        covered = sum(abs(held.get(v, 0.0)) for v in listings if v not in missing) / (total or 1.0)
        stop = bisect_left(sessions, formation)  # the rows a formation reads end before it
        kept = sessions[max(0, stop - required + len(forward)) : stop]
        if not covered:
            return _unevaluated("risk_research.positions_outside_the_risk_axis", covered)
        if len(kept) + len(forward) != required:
            return _unevaluated("risk_research.return_surface_short_of_the_date", covered)
        columns = [surface.epoch.ordered_listing_ids.index(v) for v in listings]
        source = canonical_hash({"surface": surface.surface_hash, "carried": hashes})
        sectors = sector_history(workspace, classification.sector_revision).subset(listings)

        def model() -> FactorIdiosyncraticRiskSurface:
            returns = np.vstack([reader.read_sessions(surface, kept)[:, columns], forward])
            held_sessions = (*kept, *gap[: len(forward)])
            days = (formation,)
            models = risk_desk.day_risks(
                days, held_sessions, returns, listings, classification, source, sectors
            )
            return models[formation].surface

        return _DatedBook(
            formation=formation,
            listings=listings,
            weights=np.asarray([0.0 if v in missing else held.get(v, 0.0) for v in listings]),
            uncovered={v: w for v, w in held.items() if w and (v in missing or v not in listings)},
            covered=covered,
            source=source,
            bound=bound,
            sectors=sectors,
            model=model,
        )

    read = None if later is None else later.content()
    follows = (*bound, positions.position_hash, [*held.items()], surface.surface_hash)
    return _DatedSources((*follows, session, sessions[-1], gap, read), book)


def _issued_market(updates: Any, readback: Mapping[str, Any]) -> LocalQAMarketSnapshot | None:
    """Read the market basis of the last decision in this publication's own history."""
    if updates is None or (chosen := _last_decided(readback)) is None:
        return None
    try:
        market: LocalQAMarketSnapshot = updates.updates.store.load_decision_observation(
            chosen["source_snapshot_hash"]
        )
    except (ValueError, OSError, KeyError):
        return None
    return market


def _file_asked(readback: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """What a strategy's file was asked for the day of an update; None for any other book. A file
    another strategy replaced is asked for no later day: its last update settles what the one
    before it had asked, which stands in the same sealed history."""
    asked = _last_asked(readback) or {}
    return asked if asked.get("kind") == "FileDayAnswer" else None


def _last_decided(readback: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The last publication of an update's line that decided a day."""
    days = (readback.get("publication") or {}, *reversed(readback.get("history") or ()))
    return next((day for day in days if day.get("pending_proposal")), None)


def _last_asked(readback: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """What the last day an update decided was decided from, by the update's own sealed record."""
    decided = _last_decided(readback)
    asked: Mapping[str, Any] | None = decided["pending_proposal"].get("input") if decided else None
    return asked


def _listed_book(
    workspace: Path, readback: Mapping[str, Any], positions: PortfolioUpdatePositions
) -> _DatedBook | dict[str, Any]:
    """A strategy file's book by what was known when the file was asked: beside the returns of the
    list it was asked over, and of the workspace's own where both are of one market, on the
    sessions of its own exchange, with the Sector last said of each company by then. Those of
    which none was held move together as one group. A name is covered once it has traded for the
    whole stretch the model is fitted on; a younger one stands outside.

    Raises:
        ValueError: The positions are no file's, or the prices held do not reach back as far as
            the model reads.
    """
    if (asked := _file_asked(readback)) is None:
        raise ValueError("risk_research.installed_risk_surface_absent")
    day, known_us = positions.schedule.formation_session, int(asked["known_us"])
    recipe_hash, required = risk_desk.day_model()
    of = list_asked(asked)
    venue = None if of is None else of.venue
    began, before_it = sessions_held(workspace, of=venue)[0], day - timedelta(days=1)
    axis = closed_sessions(began, before_it, known_us=known_us, of=venue)[-required - 1 :]
    if len(axis) <= required:
        return _unevaluated("risk_research.return_surface_short_of_the_date")
    held = {k: w for k, w in zip(readback["listing_labels"], positions.weights, strict=True) if w}
    members = () if of is None else list_then(workspace, day, now_us=known_us, of=of).names
    if venue is None:  # a short list has too few of an industry to tell it from its companies
        members += listed(workspace, (day,), now_us=known_us, lived={day: known_us})[day]
    axis_names = sorted({*members, *held})
    manifest = workspace_manifest(MarketDataRepository(workspace), of=venue)
    try:
        classification, history = sectors_of(
            workspace,
            axis_names,
            manifest_revision=manifest.revision_sha256,
            known_us=known_us,
        )
    except DataError as error:
        if error.failure.code != SECTOR_NOT_KEPT:
            raise
        return _unevaluated(SECTOR_NOT_KEPT)
    simple = open_returns(workspace, axis_names, axis, known_us=known_us, of=venue)[1:]
    before = required - decomposition.INSTALLED_RISK_DECOMPOSITION_RECIPE.factor_fit_sessions
    whole = np.isfinite(simple[:before]).any(axis=0) & np.isfinite(simple[-1])
    listings = tuple(name for name, traded in zip(axis_names, whole, strict=True) if traded)
    covered = sum(held.get(name, 0.0) for name in listings) / (sum(held.values()) or 1.0)
    if not covered:
        return _unevaluated("risk_research.positions_outside_the_risk_axis")
    source, sectors = str(asked["content_hash"]), history.subset(listings)
    fitted = simple[:, whole]

    def model() -> FactorIdiosyncraticRiskSurface:
        returns = np.log1p(fitted)
        days = (day,)
        models = risk_desk.day_risks(
            days, axis[1:], returns, listings, classification, source, sectors
        )
        return models[day].surface

    return _DatedBook(
        formation=day,
        listings=listings,
        weights=np.asarray([held.get(name, 0.0) for name in listings]),
        uncovered={name: weight for name, weight in held.items() if name not in listings},
        covered=covered,
        source=source,
        bound=(
            *(classification.sector_revision, recipe_hash),
            *map(astuple, sectors.reclassifications),
            *(axis[1:], change_xxh3_128_hex(fitted.tobytes())),
        ),
        sectors=sectors,
        model=model,
        both_lists=of is not None and venue is None,
    )


@dataclass(frozen=True, slots=True)
class DatedRisk:
    """The predicted Risk of a book's positions, with every holding's part of it."""

    as_of: date
    """The session the day's model stands at."""
    volatility: float
    """Of the book's return in one session."""
    annualized: float
    systematic: float
    """The part of its variance the Sector factors carry."""
    shares: Mapping[str, tuple[float, float]]
    """Each holding's weight and its part of that variance, by its listing; one the day's model
    does not cover is not named."""
    covered: float = 1.0
    """The part of the holdings' weight that all of these are of."""


@dataclass(frozen=True, slots=True)
class _WorkedOut:
    """What a book's Risk came to. It holds no company's name, which may change under it."""

    told: DatedRisk
    specific: float
    largest: tuple[str, ...]
    """The listings of the five largest parts, a holding each, the largest first."""
    covered: float
    source: str
    unclassified: tuple[str, ...]
    """The holdings weighed with no Sector held of them."""


def _worked_out(book: _DatedBook) -> _WorkedOut:
    risk, w = risk_desk.book_risk(book.model(), book.weights), book.weights
    parts = zip(book.listings, w, risk.shares, strict=True)
    told = DatedRisk(
        as_of=book.formation,
        volatility=float(np.sqrt(risk.variance)),
        annualized=float(np.sqrt(risk.variance * TRADING_SESSIONS_PER_YEAR)),
        systematic=risk.systematic / risk.variance,
        shares={
            listing: (float(weight), float(share)) for listing, weight, share in parts if weight
        },
        covered=book.covered,
    )
    sectors = book.sectors.at(book.formation)
    five = np.argsort(-risk.shares, kind="stable")[:5]
    return _WorkedOut(
        told=told,
        specific=risk.specific / risk.variance,
        largest=tuple(book.listings[i] for i in five if w[i]),
        covered=book.covered,
        source=book.source,
        unclassified=tuple(one for one in told.shares if sectors[one] == UNCLASSIFIED),
    )


def _evaluated(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    updates: Any,
    readback: Mapping[str, Any],
    positions: PortfolioUpdatePositions,
) -> dict[str, Any]:
    risk = _date_risk(_dated_book(workspace, manifest, updates, readback, positions))
    if isinstance(risk, dict):
        return dict(risk)
    names, told = {row["listing_id"]: row for row in holdings(readback)}, risk.told
    of = list_asked(asked := _file_asked(readback) or {})
    on = [] if of is None else [asked["judged_on"]["line"], *([] if of.venue else [LIST])]
    return {
        "risk_status": "EVALUATED",
        "risk_as_of": told.as_of.isoformat(),
        "sessions_before_the_positions": _risk_session_gap(
            told.as_of, positions.schedule.entry_session, None if of is None else of.venue
        ),
        "volatility_per_session": told.volatility,
        "volatility_annualized": told.annualized,
        "systematic_share": told.systematic,
        "specific_share": risk.specific,
        "top_contributors": [
            {
                "listing_id": listing,
                "alias": names[listing]["alias"],
                "name": names[listing]["name"],
                "weight": told.shares[listing][0],
                "share": told.shares[listing][1],
            }
            for listing in risk.largest
        ],
        "covered_weight": risk.covered,
        **(
            {"without_a_sector": [names[one]["alias"] for one in risk.unclassified]}
            if risk.unclassified
            else {}
        ),
        "source_hash": risk.source,
        **({"measured_on": on} if on else {}),
        "claim": "REPORT_ONLY_NEVER_USED_FOR_WEIGHTS",
    }


def dated_risk(
    workspace: Path,
    manifest: ResearchWorkspaceManifest,
    updates: Any,
    readback: Mapping[str, Any],
    positions: PortfolioUpdatePositions,
) -> DatedRisk | str:
    """What `date_risk` answers, with every holding's part where that names the largest five; the
    reason it gives where the positions are not evaluated."""
    try:
        risk = _date_risk(_dated_book(workspace, manifest, updates, readback, positions))
        return str(risk["reason"]) if isinstance(risk, dict) else risk.told
    except (ValueError, OSError, KeyError, IndexError, RuntimeError) as error:
        return safe_failure_code(str(error)) or "risk_research.date_risk_unavailable"


def _date_risk(sources: _DatedSources) -> _WorkedOut | dict[str, Any]:
    """What the day's model says of the book, worked out once while its sources stand."""
    canonical = json.dumps(sources.bound, allow_nan=False, separators=(",", ":"), default=str)
    key = (change_xxh3_128_hex(canonical.encode("utf-8")), canonical)
    cached = _DATE_RISK.get(key)
    if cached is not None:
        return cached
    book = sources.book()
    risk = _DATE_RISK[key] = book if isinstance(book, dict) else _worked_out(book)
    return risk


def _later_market(
    workspace: Path,
    surface: CausalRiskReturnSurface,
    listings: tuple[str, ...],
    sessions: tuple[date, ...],
    issued: LocalQAMarketSnapshot,
) -> _Later | None:
    """The issued observations over the surface's last session and the gap it can cover."""
    market = MarketDataRepository(workspace)
    try:
        universe = market.load_universe_manifest_revision(surface.epoch.universe_manifest_revision)
        scope = market.listing_scope(universe, listing_ids=listings)
    except (ValueError, OSError, KeyError):
        return None
    bars: dict[str, list[dict[str, Any]]] = {listing.listing_id: [] for listing in scope}
    actions: dict[str, list[CorporateActionEvent]] = {listing: [] for listing in bars}
    days = frozenset(sessions)
    for bar in issued.bars:
        if bar.listing_id in bars and bar.session_date in days:
            bars[bar.listing_id].append(asdict(bar))
    for action in issued.actions:
        if action.listing_id in actions and sessions[0] <= action.effective_date <= sessions[-1]:
            actions[action.listing_id].append(action)
    sources = {
        listing: (pa.Table.from_pylist(rows, schema=RAW_BAR_SCHEMA), tuple(actions[listing]))
        for listing, rows in bars.items()
    }
    return _Later(universe, scope, sessions, sources)


def _carried(
    later: _Later | None, listings: tuple[str, ...]
) -> tuple[NDArray[np.float64], list[str]] | None:
    """The returns of the sessions after the surface's last, derived as the surface's own.

    A listing the workspace's market data lacks stays NaN; None when none derives.
    """
    if later is None:
        return None
    returns = np.full((len(later.sessions) - 1, len(listings)), np.nan)
    hashes: list[str] = []
    for listing in later.scope:
        try:
            rows = listing_returns(later.universe, listing, later.sessions, later.sources)
        except RiskReturnSurfaceError:
            continue
        returns[:, listings.index(listing.listing_id)] = [r["open_total_return_log"] for r in rows]
        hashes.extend(str(row["row_hash"]) for row in rows)
    return (returns, hashes) if hashes else None
