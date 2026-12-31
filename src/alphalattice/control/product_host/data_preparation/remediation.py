"""Host-sealed Data choices over existing pre-Factor and maintenance case owners.

Selections remain separate from deterministic execution; no raw-data mutation
or model-derived data-truth authority is granted by a confirmation.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any, Final, Literal, cast
from uuid import UUID

from alphalattice.control.data_platform.contracts import (
    DataRemediationExecutionReceipt,
    DataRemediationExecutionSubmission,
)
from alphalattice.control.data_platform.data_decision_rule import (
    ADJUSTMENT_SEGMENTS,
    AGENT_CHOICE,
    AUDIT,
    KEPT,
    PANEL_CELLS,
    QUARANTINE,
    RAW_REBASES,
    RETAIN,
    DataDecisionRule,
    KeptListing,
    KeptObservations,
    KeptPanel,
    rule_receipt,
)
from alphalattice.control.data_platform.delegation import DataIssueDelegation
from alphalattice.control.guanyin.data.workspace_maintenance import maintenance_failure_detail
from alphalattice.control.product_host.composition.plain_refusals import task_record_refusal
from alphalattice.control.product_host.composition.research_workspace import (
    RESEARCH_WORKSPACE_MANIFEST_NAME,
    ResearchWorkspaceManifest,
    read_research_workspace_manifest,
)
from alphalattice.control.product_host.composition.strategy_tasks import latest_by_strategy
from alphalattice.control.product_host.composition.task_kinds import DECISION_ADVANCEMENT_SCHEMA
from alphalattice.control.product_host.data_preparation.left_out import (
    exclusions_in,
    left_out,
    left_out_by_update,
)
from alphalattice.foundation.feature_engine.inputs.contracts import ListingQuarantine
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputAgentCase,
    FeatureInputGateway,
    FeatureInputGovernanceService,
    QuarantineContinuation,
    QuarantineContinuationRefusal,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.feature_engine.storage.value_store import rows_apart
from alphalattice.foundation.market_data_ops.runtime.remediation import (
    PolicyDecision,
    RemediationAction,
    RemediationOption,
    canonical_hash,
)
from alphalattice.foundation.market_data_ops.sources.contracts import (
    DataRemediationProposal,
)
from alphalattice.foundation.market_data_ops.sources.manifest import UniverseManifest
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.foundation.market_data_ops.storage.world import world_listing
from alphalattice.interface.local_application.cli_contract import (
    REQUEST_PROVENANCE,
    refusal_words,
)
from alphalattice.interface.local_application.failure_codes import public_failure
from alphalattice.interface.local_application.message_catalog import filled
from alphalattice.interface.local_application.portfolio_research import (
    PortfolioResearchOperationRequest,
)
from alphalattice.protocols.actor_execution import (
    ActorKind,
)
from alphalattice.protocols.plugin_contract.readers import NotHeld, TableDataCase

if TYPE_CHECKING:
    from pathlib import Path

    from alphalattice.control.product_host.composition.application_session import (
        WorkspaceApplicationSession,
    )
    from alphalattice.control.task_control.contracts import TaskRecord
    from alphalattice.control.task_control.registry import (
        DuckDbTaskControlRegistry,
        TaskRecordBatch,
    )
from alphalattice.control.data_platform.remediation_case import (
    matching_raw_retention_proof,
    raw_retention_decision_proofs,
    seal_validated_data_remediation_execution,
)
from alphalattice.control.task_control.contracts import TaskLifecycle, WorkItemLifecycle
from alphalattice.foundation.data_layer.log import uuid7
from alphalattice.kernel.identity import is_blake3


def stopped_days(tasks: Iterable[TaskRecord]) -> list[TaskRecord]:
    """Each strategy's latest dated update among these, where it waits or stopped."""
    latest = latest_by_strategy(
        (t for t in tasks if t.input.input_schema_id == DECISION_ADVANCEMENT_SCHEMA), "package_id"
    )
    return [t for t in latest.values() if t.lifecycle.value in {"DEFERRED", "BLOCKED"}]


def superseded_preparations(
    registry: DuckDbTaskControlRegistry, tasks: Iterable[TaskRecord]
) -> frozenset[str]:
    """The preparation Tasks a successor supersedes, by id.

    A successor supersedes its source while it can resume: still on its way, stopped, or
    cancelled after it verified a stage to resume from. One cancelled before any stage verified
    holds nothing, so its source stands again; counting it hid a still-valid original, and the
    next plan was refused `workspace_preparation.existing_data_requires_explicit_binding`.

    Args:
        registry: Task Control, whose work items say what a cancelled successor verified.
        tasks: The workspace's Tasks.

    Returns:
        The ids of the preparation Tasks a successor supersedes.
    """
    return frozenset(
        str(task.input.payload["source_task_id"])
        for task in tasks
        if task.task_kind == "workspace_preparation"
        and task.input.payload.get("source_task_id")
        and (task.lifecycle is not TaskLifecycle.CANCELLED or _holds_a_stage(registry, task))
    )


def _holds_a_stage(registry: DuckDbTaskControlRegistry, task: TaskRecord) -> bool:
    return any(
        item.lifecycle is WorkItemLifecycle.VERIFIED for item in registry.work_items(task.task_id)
    )


def preparation_replan_refusal(
    registry: DuckDbTaskControlRegistry, workspace: Path, task: TaskRecord
) -> str | None:
    """Why no plan can resume this stopped preparation, or None.

    The one rule its plan, its recovery view and its data decisions' continuation read, so none
    offers a resuming plan that the plan refuses or answers with another predecessor.
    """
    if task.lifecycle is TaskLifecycle.RECOVERY_REQUIRED:
        return "workspace_preparation.resume_in_place"
    if task.lifecycle not in {TaskLifecycle.BLOCKED, TaskLifecycle.CANCELLED}:
        return "workspace_preparation.resume_scope_changed"
    if (
        task.failure_code == "data.current_universe_no_feature_ready_listings"
        and task.input.payload["plan"].get("information_cutoff_at") is not None
    ):
        return task.failure_code
    if read_research_workspace_manifest(workspace).experiment_inputs:
        return "workspace_preparation.inputs_already_published"
    if str(task.task_id) in superseded_preparations(registry, registry.tasks()):
        return "workspace_preparation.resume_scope_changed"
    if task.lifecycle is TaskLifecycle.CANCELLED and not _holds_a_stage(registry, task):
        return "workspace_preparation.nothing_captured_to_resume"
    return None


def reread_data_issues(code: str) -> dict[str, object]:
    """A stale selection recovers through the current cases, without applying any effect."""
    return {
        "status": "REFUSED",
        "failure_code": code,
        "next_action": "DATA_ISSUES",
        "next_requests": {"issues": {"operation": "DATA_ISSUES"}},
        "effect_applied": False,
    }


def _choice_request(
    operation: Literal["DATA_ISSUE_PREVIEW", "DATA_ISSUE_CONFIRM", "DATA_ISSUE_DELEGATE"],
    case: FeatureInputAgentCase,
    option: RemediationOption,
) -> dict[str, str]:
    return {
        "operation": operation,
        "data_issue_case_token": case.case_token,
        "data_issue_evidence_hash": case.evidence_hash,
        "data_issue_option_id": option.option_id,
        "data_issue_option_hash": option.option_hash,
    }


_RULE_SAID: Final = "data.issues.decided_by_rule"
"""The rule's disclosure in one sentence of the catalog, each slot filled by its name, so a page
and a command find its Chinese by it; held cases count toward no bound and are named apart."""
_RULE_CAVEATS: Final = {
    RETAIN: filled("data.decision.kept_as_reported", {}, locale="en"),
    QUARANTINE: filled("data.decision.set_aside", {}, locale="en"),
    AUDIT: "Its source changed a stored price or dividend; its whole history was read again.",
    KEPT: filled("data.decision.precision_kept", {}, locale="en"),
}
"""What each choice of the Host's rule means for the research, said beside the listing."""
_TOO_FEW_LEFT: Final = frozenset({"PANEL_COVERAGE_BELOW_MINIMUM", "PANEL_SECTOR_BELOW_MINIMUM"})
"""The Panel's own floors, which refuse setting one more listing aside."""
_ASIDE_FOR: Final = {
    "data.unexplained_raw_move": (filled("data.decision.set_aside_for_a_move", {}, locale="en")),
    "data.price_action_sentinel_quarantine": (
        filled("data.decision.set_aside_for_a_price", {}, locale="en")
    ),
}
"""Why the rule set a listing aside, by its case's own code; any other says only that it did."""
_PANEL_CAVEAT: Final = filled("data.decision.panel_kept", {}, locale="en")
"""The caveat beside a listing's stored Feature values kept, with how many."""
_FACTOR_CAVEAT: Final = filled("data.decision.history_scaled", {}, locale="en")
"""A kept back-adjustment's caveat, beside its segments: each first and last session and factor."""
_REBASE_CAVEAT: Final = filled("data.decision.split_scaled", {}, locale="en")
"""A kept split's caveat, beside its rebases: each ex-date, first and last session rebased, price
and volume factor and receipt."""
_KEPT_OBSERVATIONS_CAVEAT: Final = (
    "After a split, these stored observation rows and blocks kept their bytes: their recomputed "
    "values differed only within the rule's agreement."
)
"""The caveat beside an update's observations kept as stored."""


def kept_observation_rows(
    retained: Sequence[KeptObservations], symbols: Mapping[str, str]
) -> dict[str, list[dict[str, Any]]]:
    """Each update's observations kept as stored, named as its delivery shows them; none, none."""
    return {"kept_observations": rows} if (rows := _kept_rows(retained, symbols)) else {}


def _kept_rows(
    retained: Sequence[KeptObservations], symbols: Mapping[str, str]
) -> list[dict[str, Any]]:
    return [
        {
            "observation_snapshot_hash": snapshot,
            "kept_rows": [
                {"listing_id": listing, "symbol": symbols.get(listing), "receipt_hash": receipt}
                | {"rows": count, "largest_relative_difference": largest}
                for listing, receipt, count, largest in rows
            ],
            "kept_blocks": list(blocks),
            "rebase_agreement": list(agreement),
            "caveat": _KEPT_OBSERVATIONS_CAVEAT,
        }
        for snapshot, rows, blocks, agreement in retained
    ]


class WorkspaceDataIssueApplication:
    """Human choice over the existing persisted Feature Input catalog.

    Confirmation seals intent only. The maintenance owner re-evaluates source
    evidence before applying it; the response never claims an unexecuted effect.
    """

    def __init__(
        self,
        session: WorkspaceApplicationSession,
        clock: Callable[[], datetime],
        *,
        recorded_data_confirmation: Callable[..., bool] | None = None,
        preparation_current: Callable[[TaskRecord], bool] | None = None,
        held_listings: Callable[[], Collection[str]] | None = None,
    ) -> None:
        """Wire retained mutation authority, Data/Panel readers and exact issue delegation.

        Args:
            session: Retained workspace writer/task session.
            clock: Explicit observed-time source.
            recorded_data_confirmation: Original authority for retained rule decisions.
            preparation_current: Owner predicate for exact continuation; absent fails closed.
            held_listings: What the workspace's books hold; absent, every case is the person's.
        """
        self.session = session
        self.clock = clock
        self.preparation_current = preparation_current
        self.held_listings = held_listings
        self.market = MarketDataRepository(session.workspace)
        self.panel = PanelStateRepository(self.market.database, market_data=self.market)
        self.retention_proofs = partial(
            raw_retention_decision_proofs,
            self.panel,
            self.market,
            historical_authority=recorded_data_confirmation,
        )
        self.delegation = DataIssueDelegation(session.workspace)

    def operate(
        self, request: PortfolioResearchOperationRequest, caller: str, delegated_by: str | None
    ) -> dict[str, object]:
        """Route the admitted data choice and recover a stale choice through its current read."""
        assert request.data_issue_case_token is not None
        assert request.data_issue_evidence_hash is not None
        assert request.data_issue_option_id is not None
        assert request.data_issue_option_hash is not None
        if request.operation == "DATA_ISSUE_DELEGATE":
            assert request.task_id is not None
        choice = dict(
            case_token=request.data_issue_case_token,
            evidence_hash=request.data_issue_evidence_hash,
            option_id=request.data_issue_option_id,
            option_hash=request.data_issue_option_hash,
        )
        if request.operation == "DATA_ISSUE_PREVIEW":
            return cast(
                dict[str, object],
                self.preview(**choice, delegated_by=delegated_by),
            )
        if request.operation == "DATA_ISSUE_DELEGATE":
            return cast(
                dict[str, object],
                self.delegate(**choice, task_id=request.task_id, caller=caller),
            )
        try:
            return cast(
                dict[str, object],
                self.confirm(**choice, caller=caller, grant_hash=request.data_issue_grant_hash),
            )
        except ValueError as error:
            if not str(error).startswith(
                (
                    "feature_input.resolution_conflict",
                    "feature_input.case_no_longer_pending",
                    "feature_input.option_changed",
                )
            ):
                raise
            return reread_data_issues(public_failure(error, "feature_input.refused"))

    def _cases(
        self,
        *,
        limit: int | None = None,
        cursor: str | None = None,
        manifest_revision: str | None = None,
    ) -> tuple[FeatureInputAgentCase, ...]:
        if manifest_revision is None:
            if not self.market.path.is_file():
                return ()
            readiness = self.market.readiness.load("us-current-index-research")
            if readiness is None or readiness.active_manifest_revision is None:
                return ()
            manifest_revision = readiness.active_manifest_revision
        return tuple(
            FeatureInputAgentCase.read_document(document)
            for document in self.panel.feature_input_case_documents(
                manifest_revision,
                limit=limit,
                after_token=cursor,
            )
        )

    def for_table(
        self, subjects: Mapping[str, str], sessions: Sequence[date], *, keyed: bool
    ) -> tuple[TableDataCase, ...]:
        """Read current open cases and dated source exclusions for the table's names."""
        manifest = self._active_manifest()
        if manifest is None:
            raise NotHeld("table.coverage_cases_not_held")
        if keyed:
            symbols = subjects
        else:
            symbols = {
                listing: symbol
                for listing, symbol in self._symbols(manifest).items()
                if symbol in subjects
            }
            if set(symbols.values()) != subjects.keys():
                raise NotHeld("table.coverage_cases_not_held")
        first, last = sessions[0], sessions[-1]
        result = []
        for case in self._cases(manifest_revision=manifest.revision_sha256):
            for item in case.evidence:
                symbol = symbols.get(item.listing_id)
                if symbol is None:
                    continue
                bounds = (day for day in item.unexplained_sessions if first <= day <= last)
                if item.unexplained_sessions:
                    matching = tuple(bounds)
                    if not matching:
                        continue
                    start, end = min(matching), max(matching)
                else:
                    start, end = max(first, item.range_start), min(last, item.range_end)
                    if start > end:
                        continue
                result.append(
                    TableDataCase(symbol, start, end, case.failure_code, "open", case.case_token)
                )
        result.extend(
            TableDataCase(symbol, start, end, why, "set_aside")
            for symbol, start, end, why in exclusions_in(self.panel, symbols, sessions)
        )
        return tuple(
            sorted(result, key=lambda item: (item.first, item.symbol, item.kind, item.reason))
        )

    def _case_index(
        self,
        manifest: UniverseManifest | None,
        *,
        limit: int = 25,
        cursor: str | None = None,
        case_token: str | None = None,
    ) -> tuple[
        tuple[FeatureInputAgentCase, ...], tuple[FeatureInputAgentCase, ...], dict[str, object]
    ]:
        """Every current case named in a line, beside the page of whole ones.

        A whole page of cases is longer than an agent's tool return (AX1d cut it five times),
        so the answer names every case and its count first; ``--section case_index`` reads just
        that, and ``next_page`` the next whole cases.
        """
        if manifest is None:
            return (), (), {"case_count": 0, "case_index": []}
        every = self._cases(manifest_revision=manifest.revision_sha256)
        selected = (
            tuple(case for case in every if case.case_token == case_token)
            if case_token is not None
            else tuple(case for case in every if cursor is None or case.case_token > cursor)[
                : limit + 1
            ]
        )
        return (
            every,
            selected,
            {
                "case_count": len(every),
                "case_index": [
                    {
                        "case_token": case.case_token,
                        "failure_code": case.failure_code,
                        "listing_count": len(case.listing_ids),
                    }
                    for case in every
                ],
            },
        )

    def current_decisions_ready(self, *, proofs=None, resolutions=None, cases=None) -> bool:
        """All active cases have a standing choice for preparation to revalidate."""
        manifest = self._active_manifest()
        if manifest is None:
            return False
        now = self.clock()
        # Its byte proofs read the Panel's files, never the store's: it keeps a Host's writable
        # instance (`proves_bytes`), so preparation's next write opens nothing.
        with self.market.database.retain(read_only=True, proves_bytes=False):
            cases = (
                cases
                if cases is not None
                else self._cases(manifest_revision=manifest.revision_sha256)
            )
            if not cases:
                return False
            proofs = proofs if proofs is not None else self.retention_proofs()
            if resolutions is None:
                resolutions = {
                    FeatureInputAgentCase.read_document(d).case_token: r
                    for d, r in self.panel.feature_input_decisions()
                }
            for case in cases:
                resolution = resolutions.get(case.case_token)
                if resolution is None:
                    continued = matching_raw_retention_proof(
                        panel_state=self.panel,
                        market_data=self.market,
                        candidate_manifest=manifest,
                        case=case,
                        proofs=proofs,
                    )
                    if continued is not None:
                        continue
                if (
                    resolution is None
                    or resolution.get("effect", {}).get("failure_reasons")
                    or self._wait_elapsed(resolution, now)
                ):
                    return False
        return True

    def _continuation(self, task: TaskRecord) -> tuple[str, str, dict[str, str]] | None:
        """The request that continues one stopped Task, or None where no plan can resume it."""
        plan = task.input.payload["plan"]
        if task.task_kind != "workspace_preparation":
            run = {"update_plan_hash": plan["content_hash"]}
            return "DATA_UPDATE_RUN", "/api/data-update/run", run
        if self.preparation_current is None or not self.preparation_current(task):
            return (
                "WORKSPACE_PREPARE_PLAN",
                "/api/workspace/preparation/plan",
                {"recovery_task_id": str(task.task_id)},
            )
        registry = self.session.task_control_registry
        if task.lifecycle.value == "BLOCKED" and preparation_replan_refusal(
            registry, self.session.workspace, task
        ):
            return None
        # A decided stop resumes the same Task at its retained stage.
        confirm = {"preparation_plan_hash": plan["plan_hash"]}
        return "WORKSPACE_PREPARE_CONFIRM", "/api/workspace/preparation/confirm", confirm

    def _governance(self) -> FeatureInputGovernanceService:
        """The same judgement owner the maintenance cycle uses, over the same stores."""
        return FeatureInputGovernanceService(
            market_data=self.market,
            panel_state=self.panel,
            mutation_gate=self.session.mutation_gate,
            gateway=FeatureInputGateway(),
        )

    @staticmethod
    def _ruled_choice(saved: Any) -> tuple[str, str] | None:
        """Disclose only an applied choice whose rule hash names its Host signer."""
        signed = rule_receipt(saved)
        return signed if signed is not None and signed[0] in _RULE_CAVEATS else None

    @staticmethod
    def _rule_rows(
        case: FeatureInputAgentCase,
        choice: tuple[str, str],
        symbols: dict[str, str],
        active: set[str],
        seen: dict[Any, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """One row per listing a ruled case names; the same anomaly re-raised over a longer
        window (its signature, never its range) under the same rule folds into its row."""
        moves = {item.listing_id: item.anomaly_signature_hash for item in case.evidence}
        option, rows = choice[0], []
        for listing in case.listing_ids:
            if (key := (listing, *choice, moves.get(listing))) in seen:
                seen[key]["_cases"].add(case.case_token)
                continue
            seen[key] = {
                "_cases": {case.case_token},
                "listing_id": listing,
                "symbol": symbols.get(listing),
                "option_id": option,
                "caveat": _RULE_CAVEATS[option]
                if option != QUARANTINE
                else _ASIDE_FOR.get(case.failure_code, _RULE_CAVEATS[option])
                if listing in active
                else "The earlier quarantine is no longer active; this listing was readmitted.",
            }
            rows.append(seen[key])
        return rows

    def _on_holdings(self, cases: Sequence[FeatureInputAgentCase]) -> frozenset[str]:
        """The cases whose choice changes what a book holds, by token, and so are the person's;
        every one where the holdings cannot be read."""
        if not cases:
            return frozenset()
        every = frozenset(case.case_token for case in cases)
        try:
            held = None if self.held_listings is None else set(self.held_listings())
        except (KeyError, OSError, ValueError):
            held = None
        if held is None:
            return every
        return frozenset(c.case_token for c in cases if held & set(c.listing_ids))

    @staticmethod
    def _ruled(resolution: dict[str, object] | None, continuation: Any) -> bool:
        """Whether the Host's rule settled a case: by its own applied choice, or by an earlier one
        the case continues under."""
        if continuation is not None:
            return bool(continuation.actor_kind == ActorKind.HOST_FALLBACK.value)
        return resolution is not None and rule_receipt(resolution) is not None

    def left_out(
        self,
        session: date | None = None,
        *,
        names: Mapping[str, str] | None = None,
        sold: Collection[str] = (),
        held: Collection[str] = (),
    ) -> list[dict[str, Any]]:
        """What a person is told of the workspace's data faults: `left_out` for one session's
        result, in the names its page gives, or for the day it is read, before any page."""
        if self._active_revision() is None:
            return []
        if names is None:
            from ..composition.company_name_display import company_names  # lazy: on use

            names = company_names(self.session.workspace, None)
        on = session or self.clock().date()
        return left_out(self.market, self.panel, names, on, sold=sold, held=held)

    def left_out_by(self, task: TaskRecord) -> list[dict[str, Any]]:
        """The companies that this update set aside, in `left_out`'s form, while they stay so."""
        if not self.market.path.is_file():
            return []
        from ..composition.company_name_display import company_names  # lazy: on use

        live = {TaskLifecycle.QUEUED, TaskLifecycle.RUNNING}
        ended = None if task.lifecycle in live else task.updated_at
        names = partial(company_names, self.session.workspace, None)
        return left_out_by_update(self.market, names, task.admitted_at, ended)

    def rule_decisions(
        self,
        manifest: UniverseManifest | None = None,
        every: tuple[FeatureInputAgentCase, ...] | None = None,
        *,
        input_available: bool = True,
        manifest_revision: str | None = None,
        choices=None,
        case_tokens: set[str] | None = None,
        audits: Sequence[tuple[str, str]] | None = None,
        held: Collection[str] | None = None,
        kept: Sequence[KeptListing] = (),
        retained: Sequence[KeptObservations] = (),
        panel: Sequence[KeptPanel] = (),
        days: Sequence[TaskRecord] = (),
    ) -> dict[str, Any] | None:
        """The data issues the Host's rule decided, in one line.

        Each listing with its choice and caveat, the population left after its quarantines, and
        the rule's identity; None when it decided none. Host-signed choices include first-use
        preparation and dated books' workspace policy, among open and resolved cases. The same
        move re-raised (history re-acquired, so a new case) folds into its one row. Each
        full-history audit the rule approved is a row too, and the words name whose rule decided.
        An update's observations kept as stored under the rebase agreement are named beside them.
        """
        if not input_available:
            return None
        if manifest_revision is not None:
            manifest = self.market.load_universe_manifest_revision(manifest_revision)
        elif manifest is None:
            manifest = self._active_manifest()
        if manifest is None:
            return None
        if every is None and manifest_revision is None:
            every = self._cases(manifest_revision=manifest.revision_sha256)
        choices = choices if choices is not None else self.panel.feature_input_decisions()
        active = (
            None
            if manifest_revision is not None
            else {
                q.listing_id
                for q in self.panel.active_listing_quarantines(
                    manifest.revision_sha256, include_profile_history=True
                )
            }
        )
        manifests = {manifest.revision_sha256: manifest}
        symbols = {item.listing_id: item.symbol for item in manifest.listings}
        names = set(symbols)
        decided, rules, aside, seen = [], set(), set(), dict[Any, dict[str, Any]]()
        for document, saved in choices:
            case = FeatureInputAgentCase.read_document(document)
            if case_tokens is not None and case.case_token not in case_tokens:
                continue
            choice = self._ruled_choice(saved)
            if choice is None:
                continue
            option, rule = choice
            rules.add(rule)
            # In a dated report, membership in the published list decides whether an
            # earlier quarantine excluded a listing from that update.
            listings = set(case.listing_ids)
            excluded = listings - names if active is None else listings & active
            if option == QUARANTINE:
                aside.update(excluded)
            if not set(case.listing_ids) <= symbols.keys():  # set aside: its own manifest names it
                if case.manifest_revision not in manifests:
                    manifests[case.manifest_revision] = self.market.load_universe_manifest_revision(
                        case.manifest_revision
                    )
                symbols |= {
                    item.listing_id: item.symbol
                    for item in manifests[case.manifest_revision].listings
                }
            decided += self._rule_rows(case, choice, symbols, excluded, seen)
        configured = self._configured()
        audit_rows, audit_rules, held, unreadable = self._audit_rows(
            choices, (audits, held, kept, panel), symbols, configured, days
        )
        decided, rules = decided + audit_rows, rules | audit_rules
        if not (decided or unreadable):  # a split's kept observations come with its kept row
            return None
        source, left = len(names | aside), len(names - aside)
        whose, origins = self._rule_origins(rules, configured)
        bounds = self._rule_bounds(decided, configured, held)
        return {
            "words": filled(
                _RULE_SAID,
                {"decider": whose, **bounds["parts"], "left": left, "names": source},
                locale="en",
            ),
            "bounds": bounds["kinds"],
            "decided": sorted(decided, key=lambda d: (d["listing_id"], d["option_id"])),
            "source_population": source,
            "effective_population": left,
            "rule_hashes": sorted(rules),
            "rules": origins,
            # A Goal whose record cannot be read is named, never a crash of the data issues.
            **({"unreadable_goals": unreadable} if unreadable else {}),
            **kept_observation_rows(retained, symbols),
        }

    def _audit_rows(
        self,
        choices: Any,
        given: tuple[
            Sequence[tuple[str, str]] | None,
            Collection[str] | None,
            Sequence[KeptListing],
            Sequence[KeptPanel],
        ],
        symbols: dict[str, str],
        configured: ResearchWorkspaceManifest | None,
        days: Sequence[TaskRecord],
    ) -> tuple[list[dict[str, Any]], set[str], Collection[str], list[dict[str, str]]]:
        """The rule's approved audits as disclosed rows, the rules that approved them, the cases
        that held its decision, and any Goal whose record could not be read: as given (a dated
        update's own Goal), else read from the Goals that hold the rule's decisions."""
        audits, held, unreadable, kept, panel = (
            self._rule_audits(choices, configured, days)
            if given[0] is None
            else (given[0], given[1] or (), [], *given[2:])
        )
        rows = (
            [
                {"listing_id": item, "symbol": symbols.get(item), "option_id": AUDIT}
                | {"caveat": _RULE_CAVEATS[AUDIT]}
                for item, _rule in audits
            ]
            + [
                {"listing_id": item, "symbol": symbols.get(item), "option_id": KEPT}
                | {"largest_relative_difference": largest, "caveat": _RULE_CAVEATS[KEPT]}
                | ({ADJUSTMENT_SEGMENTS: segments, "caveat": _FACTOR_CAVEAT} if segments else {})
                | ({RAW_REBASES: rebases, "caveat": _REBASE_CAVEAT} if rebases else {})
                for item, _rule, largest, segments, rebases in kept
            ]
            + [
                {"listing_id": item, "symbol": symbols.get(item), "option_id": PANEL_CELLS}
                | {"kept_cells": cells, "caveat": _PANEL_CAVEAT}
                for item, _rule, cells in panel
            ]
        )
        rules = {rule for _item, rule in audits} | {item[1] for item in (*kept, *panel)}
        return rows, rules, held, unreadable

    @staticmethod
    def _rule_bounds(
        decided: list[dict[str, Any]],
        configured: ResearchWorkspaceManifest | None,
        held_cases: Collection[str],
    ) -> dict[str, Any]:
        """The data cases against their bound (a row reads held when a case folded into it held
        the rule's decision, as its Goal recorded), and the count of full-history audits."""
        rule = (configured.data_decision_rule if configured else None) or DataDecisionRule()
        folded: set[str] = set()
        listings = 0  # a listing counts while one of its cases is decided, not held
        for row in decided:
            if "_cases" in row:
                tokens = row.pop("_cases")
                folded |= tokens
                row["held"] = bool(tokens & set(held_cases))
                listings += bool(tokens - set(held_cases))
        audits = sum(row["option_id"] == AUDIT for row in decided)
        held = len(folded & set(held_cases))
        cases, share = len(folded) - held, f"{rule.max_population_share:.0%}"
        return {
            # A held case is the same decision again and counts toward no bound (OP19).
            "parts": {
                "decided": cases,
                "cases": rule.max_cases,
                "share": share,
                "held": held,
                "audits": audits,
            },
            "kinds": {
                "cases": {
                    "count": cases,
                    "listings": listings,
                    "held": held,
                    "max_cases": rule.max_cases,
                    "max_population_share": rule.max_population_share,
                },
                "audits": {"count": audits},
            },
        }

    def _configured(self) -> ResearchWorkspaceManifest | None:
        """The research workspace's manifest; a data-only workspace has none, so its rule is the
        shipped default and it holds no Goal."""
        if not (self.session.workspace / RESEARCH_WORKSPACE_MANIFEST_NAME).exists():
            return None
        return read_research_workspace_manifest(self.session.workspace)

    def _rule_origins(
        self, rules: set[str], configured: ResearchWorkspaceManifest | None
    ) -> tuple[str, list[dict[str, str]]]:
        """Whose rule decided: this workspace's declared one, the shipped default, or earlier."""
        declared = configured.data_decision_rule if configured else None
        origin = {
            DataDecisionRule().rule_hash: "SHIPPED_DEFAULT",
            **({declared.rule_hash: "WORKSPACE"} if declared else {}),
        }
        sources = {origin.get(rule, "EARLIER") for rule in rules}
        words = {
            "WORKSPACE": "this workspace's rule",
            "SHIPPED_DEFAULT": "the shipped default rule",
        }
        whose = (
            words.get(next(iter(sources)), "an earlier rule")
            if len(sources) == 1
            else "several rules"
        )
        rows = [
            {"rule_hash": rule, "source": origin.get(rule, "EARLIER")} for rule in sorted(rules)
        ]
        return whose, rows

    def _rule_audits(
        self,
        choices: Any,
        configured: ResearchWorkspaceManifest | None,
        stopped: Sequence[TaskRecord],
    ) -> tuple[
        tuple[tuple[str, str], ...],
        frozenset[str],
        list[dict[str, str]],
        tuple[KeptListing, ...],
        tuple[KeptPanel, ...],
    ]:
        """The full-history audits the rule approved, the cases that held its decision and the
        listings whose stored closes or Feature values stood, read once from the ledgers that
        hold its decisions: the Goals its signed choices name and the open ones, and the Tasks
        that keep their own, a stopped day's among them."""
        from alphalattice.control.product_host.publication.goals import GoalStore

        if configured is None:
            return (), frozenset(), [], (), ()
        store = GoalStore(self.session.workspace / "artifacts", configured.workspace_id)
        named = {
            saved["receipt"]["submission"]["proposal"]["rationale"]
            .partition(";")[0]
            .partition(":")[2]
            for _document, saved in choices
            if self._ruled_choice(saved) is not None
        }
        pairs: set[tuple[str, str]] = set()
        held: set[str] = set()
        stood: set[KeptListing] = set()
        panel: set[KeptPanel] = set()
        unreadable = []
        goals = [str(goal) for goal in store.goal_ids()]
        own = {str(task.task_id) for task in stopped} | named - set(goals)
        own |= {str(task) for task in store.updates_ruled()}
        for ledger in (*goals, *sorted(own)):
            try:
                if ledger in named | own or (
                    getattr(store.head(UUID(ledger)), "state", None) == "OPEN"
                ):
                    entries = store.attributed(UUID(ledger))
                    pairs |= set(store.rule_audits(None, entries))
                    held |= store.rule_held(None, entries)
                    stood |= set(store.rule_kept(None, entries))
                    panel |= set(store.rule_panel(None, entries))
            except ValueError as error:
                failure = public_failure(error, "goal.attribution_invalid")
                unreadable.append({"goal_id": ledger, "failure_code": failure})
        return (
            tuple(sorted(pairs)),
            frozenset(held),
            unreadable,
            tuple(sorted(stood)),
            tuple(sorted(panel)),
        )

    def _escalation(
        self,
        delegated_by: str | None,
        manifest: UniverseManifest | None,
        every: tuple[FeatureInputAgentCase, ...],
        task_ids: set[str],
        days: Sequence[TaskRecord],
    ) -> dict[str, object]:
        """Why the Host's rule left the issues of a first use, or of a day the person's schedule
        ran, to their reader: past its cap (jidoka)."""
        if manifest is None or not every or (delegated_by is None and not days):
            return {}  # a data-only workspace has neither, and no research manifest to read
        from alphalattice.control.product_host.publication.goals import GoalStore

        configured = read_research_workspace_manifest(self.session.workspace)
        rule = configured.data_decision_rule or DataDecisionRule()
        store = GoalStore(self.session.workspace / "artifacts", configured.workspace_id)
        entries = (
            () if delegated_by is None else store.attributed(UUID(delegated_by.partition(":")[2]))
        )
        records = [r for r in entries if r.get("task_id") in task_ids]
        # Each stopped day no Goal owns keeps the bound it passed in its own ledger.
        records += [
            entry
            for task in days
            for entry in store.attributed(task.task_id)
            if entry.get("escalation_reason") == "RULE_BOUND_EXCEEDED"
        ]
        if delegated_by is None and not records:
            return {}
        leaving = self.market.leaving_listings(manifest.revision_sha256)
        scope = rule.scope(every, len(manifest.listings), records, leaving=leaving)
        if not scope["capped"]:
            return {}
        case_count, listing_count = scope["case_count"], scope["affected_listing_count"]
        return {
            "escalated_by_rule": {
                "words": f"{case_count} cases affect {listing_count} listings, past the "
                f"rule's cap of {rule.max_cases} cases or {rule.max_population_share:.0%} of "
                "listings. Many at once may be a source problem, "
                "so the whole set is yours to judge.",
                "listing_count": listing_count,
                "case_count": case_count,
                "rule_hash": rule.rule_hash,
            }
        }

    def _active_revision(self) -> str | None:
        """The manifest revision the workspace's data stands on now, before its body is read."""
        if not self.market.path.is_file():
            return None
        readiness = self.market.readiness.load("us-current-index-research")
        return None if readiness is None else readiness.active_manifest_revision

    def _active_manifest(self) -> UniverseManifest | None:
        revision = self._active_revision()
        return None if revision is None else self.market.load_universe_manifest_revision(revision)

    def _symbols(self, manifest: UniverseManifest) -> dict[str, str]:
        """The ticker of each listing. A quarantined one may sit outside the admitted manifest; the
        profile's source admission names every listing of the lineage."""
        source = self.market.source_admission_manifest(
            market_profile_id=manifest.profile.market_profile_id
        )
        return {
            item.listing_id: item.symbol
            for candidate in (source, manifest)
            if candidate is not None
            for item in candidate.listings
        }

    def _continued_dispositions(self, manifest: UniverseManifest) -> list[dict[str, object]]:
        """Standing quarantines carried past a recheck, read back as a chain.

        Each chain: the original decision (case, option, execution receipt,
        first row), then every continuation in order (the row, the rule, the
        evidence the recheck examined), each verified by its record hash.
        Nothing here is a clearance: the chain ends when the listing is
        requalified by the existing owner.
        """
        chains: list[dict[str, object]] = []
        symbols = self._symbols(manifest)
        for standing in self.panel.active_listing_quarantines(
            manifest.revision_sha256,
            include_profile_history=True,
            qualification_domain="MARKET_DATA",
        ):
            if standing.continued_from_quarantine_hash is None:
                continue
            lineage = {
                row.quarantine_hash: (row, lifecycle, document)
                for row, lifecycle, document in self.panel.quarantine_lineage(
                    market_profile_id=manifest.profile.market_profile_id,
                    listing_id=standing.listing_id,
                )
            }
            chain: list[QuarantineContinuation] = []
            cursor = standing.quarantine_hash
            while cursor in lineage and lineage[cursor][2] is not None:
                record = QuarantineContinuation.read_document(str(lineage[cursor][2]))
                # The stored row is the authority the record must describe.
                if record.quarantine != lineage[cursor][0]:
                    raise ValueError("feature_input.continuation_identity_mismatch")
                chain.insert(0, record)
                cursor = record.continued_from_quarantine_hash
            if cursor not in lineage or not chain:
                continue  # A chain whose root is not in this profile is not readable here.
            root = lineage[cursor][0]
            decision = self.panel.feature_input_decision_for_receipt(root.execution_receipt_hash)
            original: dict[str, object] = {
                "quarantine_hash": root.quarantine_hash,
                "execution_receipt_hash": root.execution_receipt_hash,
                "evidence_hash": root.evidence_hash,
                "reason_codes": list(root.reason_codes),
                "recheck_after_at": root.recheck_after_at.isoformat(),
                "case_token": None,
                "option_id": None,
            }
            ruled = decision is not None and rule_receipt(decision[1]) is not None
            if decision is not None:
                case_document, resolution = decision
                case = FeatureInputAgentCase.read_document(case_document)
                receipt = resolution.get("receipt")
                policy_decision = (
                    receipt.get("policy_decision") if isinstance(receipt, dict) else {}
                )
                original["case_token"] = case.case_token
                original["issue_hash"] = case.issue_hash
                original["option_id"] = (
                    policy_decision.get("option_id") if isinstance(policy_decision, dict) else None
                )
                original["receipt_hash"] = (
                    receipt.get("receipt_hash") if isinstance(receipt, dict) else None
                )
            chains.append(
                {
                    "listing_id": standing.listing_id,
                    "symbol": symbols.get(standing.listing_id),
                    "settled_by_rule": ruled,
                    "original": original,
                    "continuations": [
                        {
                            "quarantine_hash": item.quarantine.quarantine_hash,
                            "continued_from_quarantine_hash": item.continued_from_quarantine_hash,
                            "rule": item.rule,
                            "continuation_hash": item.continuation_hash,
                            "observed_at": item.observed_at.isoformat(),
                            "recheck_after_at": item.recheck_after_at.isoformat(),
                            "current_evidence_hash": item.evidence.evidence_hash,
                            "anomaly_signature_hash": item.evidence.anomaly_signature_hash,
                            "unexplained_sessions": [
                                session.isoformat()
                                for session in item.evidence.unexplained_sessions
                            ],
                            "range": [
                                item.evidence.range_start.isoformat(),
                                item.evidence.range_end.isoformat(),
                            ],
                        }
                        for item in chain
                    ],
                    "recheck_after_at": standing.recheck_after_at.isoformat(),
                    "next_check": "RECHECK_AT_DUE_TIME_NOT_AUTOMATIC_RECOVERY",
                    "claim_limit": "CONTINUED_DISPOSITION_NOT_CURRENT_CLEARANCE",
                }
            )
        return chains

    def _standing_quarantine_note(
        self,
        manifest: UniverseManifest,
        case: FeatureInputAgentCase,
        now: datetime,
        standing: dict[str, ListingQuarantine],
    ) -> dict[str, object] | None:
        """Why a pending case was raised over a listing that already carries a decision.

        The same judgement the maintenance cycle made, over the same frozen
        inputs (the standing row, the case's evidence): the reasons a
        continuation was refused, so the page says why it asks again.
        """
        notes = []
        governance = self._governance()
        for evidence in case.evidence:
            quarantine = standing.get(evidence.listing_id)
            if quarantine is None:
                continue
            judged = governance.judge_standing_quarantine(
                candidate_manifest=manifest,
                quarantine=quarantine,
                current=evidence,
                observed_at=now.astimezone(UTC),
            )
            notes.append(
                {
                    "listing_id": evidence.listing_id,
                    "quarantine_hash": quarantine.quarantine_hash,
                    "execution_receipt_hash": quarantine.execution_receipt_hash,
                    "continuation_refused": list(judged.reasons)
                    if isinstance(judged, QuarantineContinuationRefusal)
                    else [],
                }
            )
        return {"standing": notes} if notes else None

    def _waiting_tasks(self, batch: TaskRecordBatch) -> list[TaskRecord]:
        """The Tasks of one reading stopped on data that no later one replaced."""
        # Supersession and continuation need the complete Task authority. Cases remain readable.
        recorded_tasks = batch.records if not batch.refused_task_ids else ()
        superseded = superseded_preparations(self.session.task_control_registry, recorded_tasks)
        return [
            task
            for task in recorded_tasks
            if task.task_kind in {"workspace_preparation", "workspace_data_update"}
            and task.lifecycle.value in {"DEFERRED", "BLOCKED", "REVIEW_PENDING"}
            and (
                task.task_kind == "workspace_data_update"
                or str(task.failure_code or "").startswith(("data.", "feature_input."))
            )
            and str(task.task_id) not in superseded
        ]

    def _case_manifests(
        self, cases: Iterable[FeatureInputAgentCase], active: UniverseManifest | None
    ) -> dict[str, UniverseManifest | None]:
        """Each case's own manifest, read once a revision; None where it cannot be read."""
        manifests: dict[str, UniverseManifest | None] = (
            {} if active is None else {active.revision_sha256: active}
        )
        for case in cases:
            revision = case.manifest_revision
            if revision in manifests:
                continue
            try:
                manifests[revision] = self.market.load_universe_manifest_revision(revision)
            except (OSError, ValueError):
                # A readable case that names one unavailable immutable manifest is an item
                # refusal. The selected active manifest and case catalog were read above.
                manifests[revision] = None
        return manifests

    def _continued(
        self,
        case: FeatureInputAgentCase,
        manifest: UniverseManifest,
        resolution: dict[str, object] | None,
        proofs: Any,
    ) -> Any:
        """The earlier decision an undecided case continues under, if its proof matches."""
        if resolution is not None:
            return None
        return matching_raw_retention_proof(
            panel_state=self.panel,
            market_data=self.market,
            candidate_manifest=manifest,
            case=case,
            proofs=proofs,
        )

    def _case_offers(
        self,
        case: FeatureInputAgentCase,
        resolution: dict[str, object] | None,
        tasks: Iterable[TaskRecord],
        now: datetime,
        delegated_by: str | None = None,
    ) -> dict[str, dict[str, str]]:
        """The requests one case with no continued decision offers; none once it is decided."""
        offers: dict[str, dict[str, str]] = {}
        if not case.options_current_at(now) or self._decided(resolution, now):
            return offers
        for option in self._confirmable(case, resolution):
            named = f"{case.case_token}:{option.option_id}"
            offers[f"preview:{named}"] = _choice_request("DATA_ISSUE_PREVIEW", case, option)
            if delegated_by is not None:
                # The first use's agent decides each case itself: its confirm is
                # offered beside the preview, which only shows what it applies.
                offers[f"confirm:{named}"] = _choice_request("DATA_ISSUE_CONFIRM", case, option)
                continue
            for task in tasks:
                if (
                    task.task_kind == "workspace_preparation"
                    and task.lifecycle.value == "BLOCKED"
                    and task.failure_code == "data.truth_review_required"
                ):
                    offers[f"delegate:{task.task_id}:{named}"] = {
                        **_choice_request("DATA_ISSUE_DELEGATE", case, option),
                        "task_id": str(task.task_id),
                    }
        return offers

    def offered_choices(
        self, batch: TaskRecordBatch, manifest: UniverseManifest | None = None
    ) -> dict[str, dict[str, Any]]:
        """The requests of every current case that still asks for a choice.

        What a list of pending decisions takes from `readback`, over every page of cases: no
        case's evidence, history or standing quarantine is read for it.

        Args:
            batch: The caller's own reading of the Tasks, whose stopped preparations a
                delegation names.
            manifest: The active manifest the caller already read, so that both speak of one
                revision; None to look it up here.

        Returns:
            `next_requests`, each preview and delegation request by the name `readback` offers it
            under; `on_holdings`, the companies of each case whose choice is the person's.
        """
        revision = self._active_revision() if manifest is None else manifest.revision_sha256
        if revision is None:
            self.panel.feature_input_decisions()  # a store that cannot be read refuses by name
            return {"next_requests": {}, "on_holdings": {}}
        cases = self._cases(manifest_revision=revision)
        if not cases:
            return {"next_requests": {}, "on_holdings": {}}
        active = manifest or self.market.load_universe_manifest_revision(revision)
        now = self.clock()
        tasks = self._waiting_tasks(batch)
        manifests = self._case_manifests(cases, active)
        choices = self.panel.feature_input_decisions()
        proofs = self.retention_proofs(decisions=choices)
        resolutions = {FeatureInputAgentCase.read_document(d).case_token: r for d, r in choices}
        offered: dict[str, dict[str, str]] = {}
        asked: list[FeatureInputAgentCase] = []
        for case in cases:
            manifest, resolution = (
                manifests[case.manifest_revision],
                resolutions.get(case.case_token),
            )
            if manifest is None or self._continued(case, manifest, resolution, proofs) is not None:
                continue
            if offers := self._case_offers(case, resolution, tasks, now):
                offered.update(offers)
                asked.append(case)
        held = self._on_holdings(asked)
        names = {item.listing_id: item.symbol for item in active.listings} if held else {}
        return {
            "next_requests": offered,
            "on_holdings": {
                case.case_token: ", ".join(names.get(v, v) for v in case.listing_ids)
                for case in asked
                if case.case_token in held
            },
        }

    def _continuations(self, tasks):
        """Only stopped Tasks with an admitted owner way on are offered for continuation."""
        continuations = []
        next_requests: dict[str, dict[str, str]] = {}
        for task in tasks:
            if (way := self._continuation(task)) is None:
                continue
            operation, endpoint, payload = way
            next_requests[f"continue:{task.task_id}"] = {"operation": operation, **payload}
            continuations.append(
                {
                    "task_id": str(task.task_id),
                    "task_kind": task.task_kind,
                    "lifecycle": task.lifecycle.value,
                    "failure_code": task.failure_code,
                    "failure_reason": self._failure_reason(task.failure_code, task.task_kind),
                    "operation": operation,
                    "endpoint": endpoint,
                    "payload": payload,
                }
            )
        return continuations, next_requests

    def readback(
        self,
        *,
        limit: int = 25,
        cursor: str | None = None,
        case_token: str | None = None,
        delegated_by: str | None = None,
    ) -> dict[str, object]:
        """Read bounded current issue choices, recorded decisions and exact continuation grants.

        Args:
            limit: Explicit page size from 1 through 50.
            cursor: Optional exact case-token cursor.
            case_token: Select one exact case and its offers, independently of paging.
            delegated_by: The caller's own authority to confirm; no person's grant is then offered.

        Returns:
            Cases, choices, effects, grants and next requests; no current-readiness claim.

        Raises:
            ValueError: Case page bound or cursor is invalid.
        """
        if (
            not 1 <= limit <= 50
            or (cursor is not None and not is_blake3(cursor))
            or (case_token is not None and (cursor is not None or not is_blake3(case_token)))
        ):
            raise ValueError("feature_input.case_page_invalid")
        active_manifest = self._active_manifest()
        every, selected, case_index = self._case_index(
            active_manifest, limit=limit, cursor=cursor, case_token=case_token
        )
        cases = selected[:limit]
        now = self.clock()
        batch = self.session.task_control_registry.record_collection()
        tasks = self._waiting_tasks(batch)
        days = stopped_days(batch.records if not batch.refused_task_ids else ())
        continuations, next_requests = self._continuations(tasks)
        issues = []
        refused_cases: list[dict[str, object]] = []
        manifests = self._case_manifests(cases, active_manifest)
        standing_by_revision: dict[str, dict[str, ListingQuarantine]] = {}
        choices = self.panel.feature_input_decisions()
        retention_proofs = self.retention_proofs(decisions=choices)
        resolutions = {FeatureInputAgentCase.read_document(d).case_token: r for d, r in choices}
        # A first use's agent decides every case of its preparation; any other, none on a holding.
        choosing = (delegated_by or "").startswith(f"{AGENT_CHOICE}:")
        persons = self._on_holdings(cases) if choosing else frozenset()
        for case in cases:
            manifest = manifests[case.manifest_revision]
            if manifest is None:
                code = "feature_input.case_manifest_unavailable"
                words = refusal_words(f"{code}:{case.case_token}")
                issues_request: dict[str, str | int] = {"operation": "DATA_ISSUES"}
                if limit is not None:
                    issues_request["history_limit"] = limit
                if cursor is not None:
                    issues_request["history_cursor"] = cursor
                refused_cases.append(
                    {
                        "status": "REFUSED",
                        "case_token": case.case_token,
                        "failure_code": code,
                        "detail": words.get("detail")
                        or (
                            f"Data issue case {case.case_token} names a market manifest that "
                            "cannot be read; its subjects and choices are omitted. Read the "
                            "workspace and kept backups, then read Data Issues in a restored copy."
                        ),
                        "next_requests": {
                            "issues": issues_request,
                            "workspace": {"operation": "WORKSPACE_SHOW"},
                            "backups": {"operation": "WORKSPACE_BACKUPS"},
                        },
                    }
                )
                continue
            resolution = resolutions.get(case.case_token)
            continuation = self._continued(case, manifest, resolution, retention_proofs)
            refused = bool(resolution and resolution.get("effect", {}).get("failure_reasons"))
            # A wait that elapsed is a decision that ran its course: the
            # case is a choice again, and the elapsed decision reads back
            # among the prior ones rather than as the standing one.
            elapsed = self._wait_elapsed(resolution, now)
            prior_decisions: list[object] = []
            if resolution is not None:
                archived = resolution.get("prior_decisions")
                prior_decisions.extend(archived if isinstance(archived, list) else [])
                if elapsed:
                    prior_decisions.append(
                        {"receipt": resolution["receipt"], "effect": resolution["effect"]}
                    )
            if continuation is not None:
                prior_decisions.append(
                    {
                        "receipt": json.loads(continuation.receipt_document),
                        "effect": json.loads(continuation.effect_document),
                        "continued_from_manifest_revision": continuation.case.manifest_revision,
                        "continuation_receipt_hash": continuation.receipt_hash,
                    }
                )
            if continuation is None:
                own = None if case.case_token in persons else delegated_by
                next_requests.update(self._case_offers(case, resolution, tasks, now, own))
            effect = resolution.get("effect") if resolution else None
            waiting = (
                isinstance(effect, dict)
                and effect.get("retry_after_at") is not None
                and not elapsed
            )
            standing_note = None
            if resolution is None or elapsed:
                if case.manifest_revision not in standing_by_revision:
                    standing_by_revision[case.manifest_revision] = {
                        item.listing_id: item
                        for item in self.panel.active_listing_quarantines(
                            case.manifest_revision,
                            include_profile_history=True,
                            qualification_domain="MARKET_DATA",
                        )
                    }
                standing_note = self._standing_quarantine_note(
                    manifest,
                    case,
                    now,
                    standing_by_revision[case.manifest_revision],
                )
            issues.append(
                {
                    "issue_hash": case.issue_hash,
                    "case": case.document(),
                    "subjects": {
                        item.listing_id: item.symbol
                        for item in manifest.listings
                        if item.listing_id in case.listing_ids
                    },
                    "standing_quarantine": standing_note,
                    "status": "OPTION_REFUSED"
                    if refused
                    else "WAITING_FOR_RETRY"
                    if waiting
                    else "CONFIRMED_PENDING_REVALIDATION"
                    if (resolution and not elapsed) or continuation is not None
                    else "AWAITING_CHOICE",
                    "options_current": case.options_current_at(now),
                    "confirmation": "HUMAN",
                    "confirmable_option_ids": [
                        option.option_id for option in self._confirmable(case, resolution)
                    ],
                    "settled_by_rule": not elapsed and self._ruled(resolution, continuation),
                    "resolution": None if elapsed else resolution,
                    "prior_decisions": prior_decisions,
                    "continued_decision": continuation is not None,
                    "next_action": "RESUME_APPROVED_WORK"
                    if (resolution and not elapsed) or continuation is not None
                    else "SELECT_PERMITTED_OPTION",
                }
            )
        history = []
        if self.market.path.is_file() and self.market.readiness.load("us-current-index-research"):
            from ..composition.company_name_display import company_names  # lazy: on use

            names = company_names(self.session.workspace, None)
            symbols = self._symbols(active_manifest) if active_manifest is not None else {}
            for document in self.panel.feature_input_case_documents(
                None, lifecycle="RESOLVED", limit=10
            ):
                case = FeatureInputAgentCase.read_document(document)
                asked = {one: symbols[one] for one in case.listing_ids if one in symbols}
                resolution = self.panel.feature_input_resolution(case.case_token)
                history.append(
                    {
                        "case_token": case.case_token,
                        "settled_by_rule": self._ruled(resolution, None),
                        "issue_hash": case.issue_hash,
                        "listing_ids": case.listing_ids,
                        "subjects": asked,
                        "companies": {s: names[s] for s in asked.values() if s in names},
                        "sessions": sorted(
                            {day for one in case.evidence for day in one.unexplained_sessions}
                        ),
                        "failure_code": case.failure_code,
                        "resolution": resolution,
                        "claim_limit": "HISTORICAL_EFFECT_NOT_CURRENT_CLEARANCE",
                    }
                )
        following = cases[-1].case_token if len(selected) > limit else None
        if following is not None:
            # The next page, offered as the request that reads it.
            next_requests["next_page"] = {
                "operation": "DATA_ISSUES",
                "history_cursor": following,
                "history_limit": limit,
            }
        # What waits on a person, all owners' in one read, before the pages.
        next_requests["pending"] = {"operation": "PENDING_DECISIONS"}
        grants = self.delegation.active_grants(now=now)
        withdrawn = {
            (case.case_token, option.option_id)
            for case in every
            for option in case.options
            if option not in self._confirmable(case, resolutions.get(case.case_token))
        }
        for grant in grants:
            if (grant["case_token"], grant["option_id"]) in withdrawn:
                continue
            next_requests[f"confirm:{grant['grant_hash']}"] = {
                "operation": "DATA_ISSUE_CONFIRM",
                "data_issue_case_token": grant["case_token"],
                "data_issue_evidence_hash": grant["evidence_hash"],
                "data_issue_option_id": grant["option_id"],
                "data_issue_option_hash": grant["option_hash"],
                "data_issue_grant_hash": grant["grant_hash"],
            }
        answer: dict[str, object] = {
            "status": "ISSUES_PENDING"
            if cases
            else "DATA_TASK_WAITING_OR_BLOCKED"
            if tasks
            else "NO_PENDING_CASE_CATALOG",
            "issues": issues,
            **case_index,
            "continuations": continuations,
            "left_out": self._with_reopen(active_manifest, choices),
            "decided_by_rule": self.rule_decisions(
                active_manifest, every, choices=choices, days=days
            ),
            **self._escalation(
                delegated_by, active_manifest, every, {str(t.task_id) for t in tasks}, days
            ),
            "next_cursor": following,
            "recorded_decisions": history,
            "delegations": [
                {
                    "grant_hash": grant["grant_hash"],
                    "case_token": grant["case_token"],
                    "evidence_hash": grant["evidence_hash"],
                    "option_id": grant["option_id"],
                    "option_hash": grant["option_hash"],
                    "target_listing_ids": grant["target_listing_ids"],
                    "preparation_task_id": grant["preparation_task_id"],
                    "expires_at": grant["expires_at"],
                    "issued_by": grant["issued_by"],
                    "actual_executor": grant["actual_executor"],
                    "next_requests": {
                        **({"confirm": confirm} if confirm else {}),
                        "revoke": {
                            "operation": "DATA_ISSUE_REVOKE",
                            "data_issue_grant_hash": grant["grant_hash"],
                        },
                        "preparation_plan": {"operation": "WORKSPACE_PREPARE_PLAN"},
                    },
                }
                for grant in grants
                for confirm in [next_requests.get(f"confirm:{grant['grant_hash']}")]
            ],
            "continued_dispositions": (
                self._continued_dispositions(active_manifest) if active_manifest is not None else []
            ),
            "next_requests": next_requests,
            "decisions_complete": self.current_decisions_ready(
                proofs=retention_proofs, resolutions=resolutions, cases=every
            ),
            **({"delegated_by": delegated_by} if delegated_by is not None else {}),
            "claim_limit": "NO_DATA_TRUTH_OR_CURRENT_READINESS_CLAIM",
        }
        if batch.refused_task_ids:
            answer["task_refusals"] = [
                task_record_refusal(task_id) for task_id in batch.refused_task_ids
            ]
        if refused_cases:
            answer["refused_cases"] = refused_cases
        if apart := self._factor_rows_apart(active_manifest):
            answer["factor_rows_apart"] = apart
        return answer

    def _failure_reason(self, code: str | None, task_kind: str) -> dict[str, object] | None:
        """Why the Task stopped, in words the page may show, and whether a retry can help.

        The stable code is the Task's; the explanation is the recorded
        remediation failure's bounded text when the newest one carries this
        code, else the code's own user-safe detail. Nothing here is raw
        exception, Provider or model text.
        """

        if code is None:
            return None
        # The maintenance package composes the coordinator, which uses this
        # module's sealing; the registry is reached at call time.
        from alphalattice.control.data_platform.maintenance.registry import (
            DuckDbWorkspaceMaintenanceRegistry,
        )

        recorded = None
        if self.market.path.is_file():
            recorded = DuckDbWorkspaceMaintenanceRegistry(
                self.session.task_control_registry.workspace_id
            ).latest_data_remediation_failure()
        matching = recorded if recorded is not None and recorded.failure_code == code else None
        preparation_truth_review = (
            code == "data.truth_review_required" and task_kind == "workspace_preparation"
        )
        return {
            "code": code,
            "explanation": (
                "Listings need a data decision before preparation can continue. "
                "Open Data issues, choose a permitted option for each case, then continue the Task."
                if preparation_truth_review
                else matching.explanation
                if matching is not None and matching.explanation
                else maintenance_failure_detail(code)
            ),
            "retryable": matching.retryable if matching is not None else None,
            "recorded_at": (
                matching.observed_at.astimezone(UTC).isoformat() if matching is not None else None
            ),
        }

    @staticmethod
    def _wait_elapsed(resolution: dict[str, object] | None, now: datetime) -> bool:
        """Whether the standing decision is a wait whose time has passed."""
        effect = (resolution or {}).get("effect")
        retry_after = effect.get("retry_after_at") if isinstance(effect, dict) else None
        return retry_after is not None and datetime.fromisoformat(str(retry_after)) <= (
            now.astimezone(UTC)
        )

    @classmethod
    def _decided(cls, resolution: dict[str, object] | None, now: datetime) -> bool:
        """Whether a decision stands for the case, so it takes no other choice now: one is
        recorded, its effect was not refused, and it is no wait whose time has passed. The issues
        list offers it no choice and its preview refuses, as a different confirm conflicts."""
        effect = (resolution or {}).get("effect")
        refused = isinstance(effect, dict) and bool(effect.get("failure_reasons"))
        return resolution is not None and not refused and not cls._wait_elapsed(resolution, now)

    @staticmethod
    def _confirmable(
        case: FeatureInputAgentCase, resolution: Mapping[str, Any] | None
    ) -> tuple[RemediationOption, ...]:
        """The case's options a person or a grant may take. Once setting it aside was refused, as
        the listings left would be too few, neither way of setting it aside is offered again."""
        effect = (resolution or {}).get("effect") or {}
        aside = {
            RemediationAction.QUARANTINE_LISTING,
            RemediationAction.EXCLUDE_FROM_NEXT_MANIFEST,
        }
        taken = {
            RemediationAction.RETAIN_RAW_VALUE_WITH_CAVEAT,
            RemediationAction.WAIT_THEN_RETRY,
        } | (set() if _TOO_FEW_LEFT & set(effect.get("failure_reasons") or ()) else aside)
        return tuple(option for option in case.options if option.policy_args.action in taken)

    def _selection(
        self, *, case_token: str, evidence_hash: str, option_id: str, option_hash: str
    ) -> tuple[FeatureInputAgentCase, RemediationOption]:
        case = next((item for item in self._cases() if item.case_token == case_token), None)
        if case is None:
            raise ValueError("feature_input.case_no_longer_pending")
        gateway = FeatureInputGateway()
        if case.policy_hash != gateway.policy.policy_hash:
            raise ValueError("feature_input.resolution_policy_changed")
        if not case.options_current_at(self.clock().astimezone(UTC)):
            raise ValueError("feature_input.case_expired_reassess_required")
        try:
            option = gateway.validate_agent_selection(
                case,
                run_id=case.run_id,
                case_token=case_token,
                evidence_hash=evidence_hash,
                option_id=option_id,
                current_evidence_hash=case.evidence_hash,
                rediagnosis_count=case.rediagnosis_count,
            )
        except ValueError as error:
            raise ValueError("feature_input.option_changed") from error
        if option.option_hash != option_hash:
            raise ValueError("feature_input.option_changed")
        if option not in self._confirmable(case, None):
            raise ValueError(
                "feature_input.option_requires_data_owner_action:" + option.policy_args.action.value
            )
        if option not in self._confirmable(case, self.panel.feature_input_resolution(case_token)):
            raise ValueError("feature_input.option_changed")
        return case, option

    def preview(
        self,
        *,
        case_token: str,
        evidence_hash: str,
        option_id: str,
        option_hash: str,
        delegated_by: str | None = None,
    ) -> dict[str, object]:
        """Preview consequences of an exact stored issue choice without applying its effect.

        Args:
            case_token: Exact pending case identity.
            evidence_hash: Exact case evidence identity.
            option_id: Explicit installed choice identifier.
            option_hash: Exact selected option identity.
            delegated_by: The first-use delegation under which the reader confirms it itself.

        Returns:
            Human confirmation preview or case-no-longer-pending refusal; execution revalidates the
            source.
        """
        if self._decided(self.panel.feature_input_resolution(case_token), self.clock()):
            return reread_data_issues("feature_input.case_already_decided")
        try:
            case, option = self._selection(
                case_token=case_token,
                evidence_hash=evidence_hash,
                option_id=option_id,
                option_hash=option_hash,
            )
        except ValueError as error:
            if str(error) not in {
                "feature_input.case_no_longer_pending",
                "feature_input.option_changed",
            }:
                raise
            return reread_data_issues(str(error))
        choosing = (delegated_by or "").startswith(f"{AGENT_CHOICE}:")
        if choosing and self._on_holdings((case,)):
            delegated_by = None
        return {
            "status": "CONFIRMATION_REQUIRED",
            "confirmation": "HUMAN"
            if delegated_by is None
            else "AGENT"
            if choosing
            else "FIRST_USE_DELEGATION",
            "case_token": case.case_token,
            "option": option.model_dump(mode="json"),
            "consequences": {
                "action": option.policy_args.action.value,
                "target_listing_ids": list(option.target_listing_ids),
                "raw_values": "PRESERVED",
                "membership_history": "PRESERVED",
                "qualified_input": "SUBJECT_TO_REVALIDATED_EFFECT",
                "effect_applied": False,
            },
            "executors": {
                "direct_confirmation": "HUMAN",
                "delegated_confirmation": "EXTERNAL_AUTOMATION_WITH_EXACT_HUMAN_GRANT"
                if delegated_by is None
                else delegated_by,
            },
            "next_action": "DATA_ISSUE_CONFIRM",
            "next_requests": {"confirm": _choice_request("DATA_ISSUE_CONFIRM", case, option)},
            "effect_applied": False,
            "claim_limit": "STORED_CATALOG_PREVIEW_SOURCE_REVALIDATED_AT_EXECUTION",
        }

    def delegate(
        self,
        *,
        case_token: str,
        evidence_hash: str,
        option_id: str,
        option_hash: str,
        task_id: UUID,
        caller: str,
    ) -> dict[str, object]:
        """Issue an exact human grant for one blocked data-truth preparation task.

        Args:
            case_token: Exact pending case identity.
            evidence_hash: Exact case evidence identity.
            option_id: Explicit installed choice identifier.
            option_hash: Exact selected option identity.
            task_id: Exact preparation task blocked for data truth review.
            caller: Explicit caller required to be HUMAN.

        Returns:
            Retained grant and exact confirmation/preview requests; no effect is applied.

        Raises:
            ValueError: Caller, exact choice or blocked preparation scope is invalid.
        """
        if caller != "HUMAN":
            raise ValueError("feature_input.human_delegation_required")

        def issue() -> dict[str, object]:
            case, option = self._selection(
                case_token=case_token,
                evidence_hash=evidence_hash,
                option_id=option_id,
                option_hash=option_hash,
            )
            task = self.session.task_control_registry.task(task_id)
            if (
                task.task_kind != "workspace_preparation"
                or task.lifecycle.value != "BLOCKED"
                or task.failure_code != "data.truth_review_required"
            ):
                raise ValueError("feature_input.delegation_task_not_blocked_for_data_truth")
            grant = self.delegation.issue(
                case=case,
                option=option,
                task_id=str(task_id),
                plan_hash=task.input.payload["plan"]["plan_hash"],
                now=self.clock(),
            )
            return {
                "status": "DELEGATED",
                "grant": grant,
                "effect_applied": False,
                "next_requests": {
                    "confirm": {
                        **_choice_request("DATA_ISSUE_CONFIRM", case, option),
                        "data_issue_grant_hash": grant["grant_hash"],
                    },
                    "preparation_plan": {"operation": "WORKSPACE_PREPARE_PLAN"},
                },
                "claim_limit": "HUMAN_GRANTED_EXACT_SCOPE_EXECUTOR_STILL_REVALIDATES",
            }

        return self.session.mutation_gate.run(issue)

    def _factor_rows_apart(self, manifest: UniverseManifest | None) -> dict[str, object] | None:
        """The stored factor rows the newest sample worked out otherwise, by company and day."""
        found = rows_apart(self.market.path)
        if not found:
            return None
        named = self._symbols(manifest) if manifest is not None else {}
        symbols = {world_listing(listing): symbol for listing, symbol in named.items()}
        return {
            "detail": (
                f"{len(found)} stored factor rows differ from what the last update worked out from"
                " the same prices. Research goes on with the stored values. Report these rows with"
                " this version of AlphaLattice."
            ),
            "rows": [{"symbol": symbols.get(row["listing"]), **row} for row in found],
        }

    def _personal_quarantines(
        self, manifest: UniverseManifest, choices: Iterable[tuple[str, dict[str, object]]]
    ) -> dict[str, list[ListingQuarantine]]:
        """The active price exclusions a person put in place, by their original execution."""
        receipts = set()
        for _, choice in choices:
            effect, receipt = choice.get("effect"), choice.get("receipt")
            if not isinstance(effect, dict) or not isinstance(receipt, dict):
                continue
            actor = receipt.get("actor_submission")
            if isinstance(actor, dict) and actor.get("actor_kind") == ActorKind.HUMAN.value:
                receipts.add(effect.get("execution_receipt_hash"))
        if not receipts:
            return {}
        symbols = self._symbols(manifest)
        choices_by_symbol: dict[str, list[ListingQuarantine]] = {}
        for row in self.panel.active_listing_quarantines(
            manifest.revision_sha256,
            include_profile_history=True,
            qualification_domain="MARKET_DATA",
        ):
            symbol = symbols.get(row.listing_id)
            if symbol is not None and row.execution_receipt_hash in receipts:
                choices_by_symbol.setdefault(symbol, []).append(row)
        return choices_by_symbol

    def _with_reopen(
        self, manifest: UniverseManifest | None, choices: Iterable[tuple[str, dict[str, object]]]
    ) -> list[dict[str, Any]]:
        """Offer withdrawal on the current issues list; a sealed day uses its own rows."""
        rows = self.left_out()
        if manifest is None or not rows:
            return rows
        withdrawable = self._personal_quarantines(manifest, choices)
        for row in rows:
            requests = {}
            for symbol in row["symbols"]:
                standing = withdrawable.get(symbol, ())
                if len(standing) == 1:
                    requests[f"reopen:{symbol}"] = {
                        "operation": "DATA_ISSUE_REOPEN",
                        "data_issue_symbol": symbol,
                        "data_issue_quarantine_hash": standing[0].quarantine_hash,
                    }
            if requests:
                row["next_requests"] = requests
        return rows

    def reopen(
        self, *, symbol: str, quarantine_hash: str | None, direct_person: bool
    ) -> dict[str, object]:
        """Take back the current price decision under the workspace writer."""
        if not direct_person:
            return reread_data_issues("feature_input.human_confirmation_required")

        def withdraw() -> dict[str, object]:
            manifest = self._active_manifest()
            if manifest is not None:
                choices = self._personal_quarantines(manifest, self.panel.feature_input_decisions())
                rows = choices.get(symbol.upper(), ())
                if len(rows) == 1 and quarantine_hash in (None, rows[0].quarantine_hash):
                    now = self.clock()
                    withdrawal_id = str(uuid7())
                    ended = self.panel.clear_listing_quarantine(
                        quarantine_hash=rows[0].quarantine_hash,
                        qualification_receipt_hash=None,
                        cleared_at=now,
                        effective_session=now.date() + timedelta(days=1),
                        person_withdrawal_id=withdrawal_id,
                    )
                    if ended:
                        return {
                            "status": "REOPENED",
                            "symbol": symbol.upper(),
                            "withdrawal_id": withdrawal_id,
                            "next_requests": {"issues": {"operation": "DATA_ISSUES"}},
                        }
            return reread_data_issues("feature_input.quarantine_not_withdrawable")

        return self.session.mutation_gate.run(withdraw)

    def revoke(self, *, grant_hash: str, caller: str) -> dict[str, object]:
        """Revoke one human-issued delegation under the shared mutation gate.

        Args:
            grant_hash: Exact delegation grant identity.
            caller: Explicit caller required to be HUMAN.

        Returns:
            Deterministic revocation result.

        Raises:
            ValueError: Caller is not human or grant is invalid.
        """
        if caller != "HUMAN":
            raise ValueError("feature_input.human_delegation_required")
        return self.session.mutation_gate.run(
            lambda: self.delegation.revoke(grant_hash, now=self.clock())
        )

    def confirm(
        self,
        *,
        case_token: str,
        evidence_hash: str,
        option_id: str,
        option_hash: str,
        caller: str,
        grant_hash: str | None = None,
    ) -> dict[str, object]:
        """Revalidate exact choice and caller scope before recording a remediation receipt.

        Grant revocation and acceptance share the mutation gate. A recorded effect is historical
        evidence rather than current clearance; raw values and membership history remain governed by
        their owners.

        Args:
            case_token: Exact pending case identity.
            evidence_hash: Exact case evidence identity.
            option_id: Explicit installed choice identifier.
            option_hash: Exact selected option identity.
            caller: Human or exactly granted external automation.
            grant_hash: Exact delegation required for external automation, absent for human
                confirmation.

        Returns:
            Exact prior effect readback or confirmed receipt awaiting effect revalidation and
            permitted continuation.

        Raises:
            ValueError: Caller/grant/task scope, selected choice or prior resolution conflicts.
        """
        if caller not in {"HUMAN", "EXTERNAL_AUTOMATION"} or (
            caller == "EXTERNAL_AUTOMATION" and grant_hash is None
        ):
            raise ValueError("feature_input.human_confirmation_required")
        if caller == "HUMAN" and grant_hash is not None:
            raise ValueError("feature_input.human_confirmation_does_not_use_delegation")
        # The first-use goal supplies authority; its agent remains the executor. The receipt
        # carries that authority in the rationale beside the actual session's actor binding.
        provenance = REQUEST_PROVENANCE.get()
        delegated = getattr(provenance, "delegation", None)
        actor_kind = (
            ActorKind.HUMAN
            if caller == "HUMAN" and delegated is None
            else ActorKind.EXTERNAL_AUTOMATION
        )
        actor_id = (
            ":".join(value for value in (provenance.vendor, provenance.session) if value)
            or "external-automation"
            if delegated is not None and provenance is not None
            else "local-web-human"
            if caller == "HUMAN"
            else self.delegation.actor_id(grant_hash or "")
        )

        def accept() -> dict[str, object]:
            grant = (
                self.delegation.read(grant_hash, now=self.clock())
                if grant_hash is not None
                else None
            )
            prior = self.panel.feature_input_resolution(case_token)
            if (
                prior is not None
                and prior.get("effect") is not None
                and not self._wait_elapsed(prior, self.clock())
            ):
                receipt = DataRemediationExecutionReceipt.model_validate(prior["receipt"])
                decision = receipt.policy_decision
                recorded_actor = receipt.actor_submission
                authority = (
                    receipt.submission.proposal.rationale
                    if recorded_actor.actor_kind is ActorKind.EXTERNAL_AUTOMATION
                    else recorded_actor.actor_id
                    if recorded_actor.actor_kind is ActorKind.HUMAN
                    else None
                )
                matches = (
                    decision.case_token,
                    decision.evidence_hash,
                    decision.option_id,
                    decision.option_hash,
                ) == (
                    case_token,
                    evidence_hash,
                    option_id,
                    option_hash,
                ) and (
                    authority == delegated
                    if delegated is not None
                    else recorded_actor.actor_kind is actor_kind
                    and recorded_actor.actor_id == actor_id
                )
                failed = bool(prior["effect"].get("failure_reasons"))
                if not matches and not failed:
                    raise ValueError("feature_input.resolution_conflict")
                if matches:
                    return {
                        "status": "REFUSED" if failed else "ALREADY_APPLIED",
                        "failure_code": "feature_input.option_preflight_refused"
                        if failed
                        else None,
                        "receipt_hash": receipt.receipt_hash,
                        "case_token": case_token,
                        "effect": prior["effect"],
                        "next_action": "DATA_ISSUES" if failed else None,
                        "next_requests": {"issues": {"operation": "DATA_ISSUES"}},
                        "claim_limit": "HISTORICAL_EFFECT_NOT_CURRENT_CLEARANCE",
                    }
            case, option = self._selection(
                case_token=case_token,
                evidence_hash=evidence_hash,
                option_id=option_id,
                option_hash=option_hash,
            )
            if (delegated or "").startswith(f"{AGENT_CHOICE}:") and self._on_holdings((case,)):
                raise ValueError("feature_input.human_confirmation_required")
            if caller == "EXTERNAL_AUTOMATION":
                assert grant is not None
                if not self.delegation.matches_choice(grant, case, option):
                    raise ValueError("feature_input.delegation_scope_mismatch")
                try:
                    preparation = self.session.task_control_registry.task(
                        UUID(grant["preparation_task_id"])
                    )
                except (KeyError, ValueError) as error:
                    raise ValueError("feature_input.delegation_task_not_found") from error
                if (
                    preparation.task_kind != "workspace_preparation"
                    or not self.delegation.matches_resume(
                        grant,
                        task_id=str(preparation.task_id),
                        plan_hash=preparation.input.payload["plan"]["plan_hash"],
                        lifecycle=preparation.lifecycle.value,
                        failure_code=preparation.failure_code,
                    )
                ):
                    raise ValueError("feature_input.delegation_task_scope_changed")
            proposal = DataRemediationProposal(
                run_id=case.run_id,
                case_token=case_token,
                evidence_hash=evidence_hash,
                option_id=option_id,
                rationale=(
                    delegated
                    if delegated is not None
                    else "Human confirmed the displayed immutable data option."
                    if caller == "HUMAN"
                    else self.delegation.rationale(grant_hash or "")
                ),
            )
            payload = {
                "kind": "DataRemediationExecutionSubmission",
                "proposal": proposal.model_dump(mode="json"),
            }
            submission = DataRemediationExecutionSubmission(
                **payload, submission_hash=canonical_hash(payload)
            )
            receipt = seal_validated_data_remediation_execution(
                submission=submission,
                policy_decision=PolicyDecision(
                    case_token=case_token,
                    evidence_hash=evidence_hash,
                    option_id=option_id,
                    option_hash=option_hash,
                    policy_hash=canonical_hash(option.policy_args),
                    disposition=option.disposition,
                ),
                actor_kind=actor_kind,
                actor_id=actor_id,
                execution_policy_hash=case.policy_hash,
            )
            self.panel.record_feature_input_resolution(case_token, receipt.model_dump(mode="json"))
            followup = self.readback()
            requests = cast(dict[str, dict[str, str]], followup.get("next_requests", {}))
            continued = any(key.startswith("continue:") for key in requests)
            return {
                "status": "CONFIRMED_PENDING_REVALIDATION",
                "receipt_hash": receipt.receipt_hash,
                "case_token": case_token,
                "next_action": "RESUME_APPROVED_WORK",
                "decisions_complete": followup["decisions_complete"],
                "continuations": followup["continuations"],
                "next_requests": {
                    "issues": {"operation": "DATA_ISSUES"},
                    **{
                        key: (
                            {**value, "data_issue_grant_hash": grant_hash}
                            if grant_hash is not None
                            and value["operation"] == "WORKSPACE_PREPARE_CONFIRM"
                            else value
                        )
                        for key, value in requests.items()
                        if key.startswith("continue:")
                    },
                    **(
                        {}
                        if continued
                        else {"preparation_plan": {"operation": "WORKSPACE_PREPARE_PLAN"}}
                    ),
                },
            }

        return self.session.mutation_gate.run(accept)
