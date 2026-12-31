"""Host-owned readiness gate for the current-US research workspace.

The gate runs before a conversational Front Desk exists. It owns current
universe freshness, user consent, and immutable manifest transitions; agents
receive only its already-activated manifest projection.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import InitVar, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from functools import partial
from itertools import takewhile
from pathlib import Path
from uuid import UUID

from alphalattice.capabilities.data.calendar import (
    materialize_calendar_schedule,
    us_session_day_window,
)
from alphalattice.capabilities.data.market_days import session_clocks
from alphalattice.control.data_platform.candidate_requalification import (
    CandidateDataRequalification,
)
from alphalattice.control.data_platform.data_decision_rule import (
    SHIPPED_PRECISION,
    SHIPPED_REBASE_FLOOR,
    SHIPPED_REBASE_PRECISION,
)
from alphalattice.control.data_platform.index_changes import (
    IndexChangeTaken,
    IndexRule,
    IndexYes,
    Judged,
    Reading,
    judge,
)
from alphalattice.control.workspace_runtime.network_access import network_access
from alphalattice.control.workspace_runtime.storage.readiness import WorkspaceReadinessRecord
from alphalattice.foundation.feature_engine.inputs.contracts import (
    FEATURE_QUALIFICATION_DOMAINS,
    FeatureCandidateRecheck,
)
from alphalattice.foundation.feature_engine.storage.repositories import (
    FeatureStateRepository,
    PanelStateRepository,
)
from alphalattice.foundation.market_data_ops.runtime.universe_onboarding import (
    CurrentUniverseOnboarding,
    CurrentUniverseOnboardingOutcome,
    history_floor,
)
from alphalattice.foundation.market_data_ops.sources.contracts import CandidateDataRecheck
from alphalattice.foundation.market_data_ops.sources.manifest import (
    UniverseManifest,
    build_current_index_acquisition_manifest,
    build_quality_filtered_research_manifest,
    current_index_profile_id,
    read_market_profile,
)
from alphalattice.foundation.market_data_ops.sources.membership import (
    UniverseSourceObservation,
    journal_members,
    membership_effective_session,
)
from alphalattice.foundation.market_data_ops.sources.providers import (
    MarketDataProvider,
    market_provider,
)
from alphalattice.foundation.market_data_ops.sources.universe import (
    ORIGINAL_RESEARCH_WHITELIST_STANDARD,
    CurrentUniverseBootstrap,
    ResearchWhitelistStandard,
    bootstrap_from_candidate_manifest_document,
    candidate_manifest_document,
    discover_current_universe_candidates,
    membership_fingerprint,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import (
    MarketDataRepository,
    WaitingUniverseList,
)
from alphalattice.foundation.research_foundation.storage.repository import (
    ResearchFoundationStateRepository,
)
from alphalattice.kernel.identity import identity_blake3, tagged_blake3
from alphalattice.markets import Market, market


class WorkspaceReadinessStatus(StrEnum):
    """Describe initialization, source verification, Feature building and transition readiness."""

    INITIALIZATION_REQUIRED = "INITIALIZATION_REQUIRED"
    FEATURE_BUILDING = "FEATURE_BUILDING"
    RESEARCH_READY = "RESEARCH_READY"
    MANIFEST_UPDATE_PENDING = "MANIFEST_UPDATE_PENDING"
    ONBOARDING_IN_PROGRESS = "ONBOARDING_IN_PROGRESS"
    SOURCE_VERIFICATION_BLOCKED = "SOURCE_VERIFICATION_BLOCKED"
    SOURCE_CHECK_REQUIRED = "SOURCE_CHECK_REQUIRED"


class WorkspaceConsentAction(StrEnum):
    """Distinguish consent to initial acquisition from consent to refresh membership."""

    INITIALIZE = "INITIALIZE"
    REFRESH_MANIFEST = "REFRESH_MANIFEST"


@dataclass(frozen=True)
class WorkspaceReadinessConsent:
    """Retain one recorded Human consent action for a workspace market profile.

    Attributes:
        consent_id: Consent record UUID.
        market_profile_id: Market profile within the consent scope.
        action: Initialization or membership-refresh consent.
        approved_at: Recorded approval clock.
        taken_under: The rule and the standing yes this very change is taken under, where no
            person approved it itself.
    """

    consent_id: UUID
    market_profile_id: str
    action: WorkspaceConsentAction
    approved_at: datetime
    taken_under: IndexChangeTaken | None = None

    def authority(self) -> dict[str, object]:
        """Who approved the change, as its transition keeps it: the person, by their consent, or
        the rule and the yes it stands on, by the setting that keeps that yes."""
        under = self.taken_under
        if under is None:
            return {"by": "PERSON", "consent_id": str(self.consent_id)}
        return {
            "by": "RULE",
            "rule": under.rule,
            "read_on": [day.isoformat() for day in under.read_on],
            "yes_at": None if under.yes_at is None else under.yes_at.isoformat(),
            "settings_hash": under.settings_hash,
        }


@dataclass(frozen=True)
class ManifestRefreshProposal:
    """Describe the exact candidate membership transition requiring admission.

    Attributes:
        transition_id: Proposed transition identity.
        additions: Proposed symbol additions.
        removals: Proposed symbol removals.
        membership_fingerprint: Observed candidate membership commitment.
        renamed: Each company that only changed its ticker, by its old and its new one.
    """

    transition_id: str
    additions: tuple[str, ...]
    removals: tuple[str, ...]
    membership_fingerprint: str
    renamed: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class IndexChange:
    """An index's own change that no one is asked about: on the person's yes that covers it, or
    one in which no company joins or leaves.

    Attributes:
        proposal: Who joins and who leaves the approved list.
        document: The candidates the change was read as.
        read_on: The trading days that read it the same, the first one first.
        settled: Whether the next update takes it; it waits for another reading until then.
        yes: The person's yes that covers it; None where no company joins or leaves.
        names: The name of each company that joins or leaves, by its ticker.
    """

    proposal: ManifestRefreshProposal
    document: dict[str, object]
    read_on: tuple[date, ...]
    settled: bool
    yes: IndexYes | None
    names: dict[str, str]


@dataclass(frozen=True)
class WorkspaceReadinessDecision:
    """Return readiness with its activated manifest, pending proposal or stable failure.

    Attributes:
        status: Workspace readiness disposition.
        manifest: Activated research manifest when available.
        proposal: Pending membership transition when required.
        failure_code: Optional stable source/readiness cause.
        judged: Why the index-change rule left a pending transition to the person.
        change: The index's own change this check read and asks no one about.
    """

    status: WorkspaceReadinessStatus
    manifest: UniverseManifest | None = None
    proposal: ManifestRefreshProposal | None = None
    failure_code: str | None = None
    judged: Judged | None = None
    change: IndexChange | None = None


@dataclass(frozen=True)
class ReadinessOnboarding:
    """Bind a readiness transition to the retained onboarding runner and candidate bootstrap.

    Attributes:
        runner: Bounded current-universe onboarding owner.
        bootstrap: Retained current-universe candidate discovery.
        transition_id: Membership transition being prepared.
    """

    runner: CurrentUniverseOnboarding
    bootstrap: CurrentUniverseBootstrap
    transition_id: str


SourceLoader = Callable[..., CurrentUniverseBootstrap]


def guarded_membership_source(
    *,
    observed_at: datetime,
    workspace: Path | None = None,
    standard: ResearchWhitelistStandard = ORIGINAL_RESEARCH_WHITELIST_STANDARD,
) -> CurrentUniverseBootstrap:
    """Discover current membership only when the typed network control admits access.

    Args:
        observed_at: Operational observation clock; callers supply an aware instant.
        workspace: Workspace root owning the local records.
        standard: The list's standard, which names its indexes.

    Returns:
        The official current-universe candidate bootstrap.

    Raises:
        ValueError: Workspace network access is not admitted.
    """
    if not network_access(workspace, now=observed_at).allowed:
        raise ValueError("workspace_readiness.source_access_not_admitted")
    return discover_current_universe_candidates(observed_at=observed_at, standard=standard)


def build_workspace_readiness(
    market: MarketDataRepository,
    *,
    profile_path: Path,
    provider: MarketDataProvider | None = None,
    source_loader: SourceLoader | None = None,
    index_rule: IndexRule | None = None,
    of: Market | None = None,
) -> WorkspaceReadinessGate:
    """One composition for CLI, initial preparation and subsequent updates."""
    profile = read_market_profile(profile_path)
    return WorkspaceReadinessGate(
        market_data=market,
        feature_state=FeatureStateRepository(market.database, market_data=market),
        panel_state=PanelStateRepository(market.database, market_data=market),
        profile_path=profile_path,
        provider=market_provider(market.workspace, profile.provider, provider),
        _profile_id=profile.market_profile_id if of is None else of.id,
        venue=of,
        source_loader=source_loader
        if source_loader is not None
        else partial(guarded_membership_source, workspace=market.workspace),
        index_rule=index_rule,
    )


def list_named(standard: ResearchWhitelistStandard) -> dict[str, ResearchWhitelistStandard]:
    """What a membership source is asked with for a list of `standard`; nothing for the original,
    which every source answers with."""
    original = ORIGINAL_RESEARCH_WHITELIST_STANDARD.construction_rule
    return {} if standard.construction_rule == original else {"standard": standard}


def _own_list(record: WorkspaceReadinessRecord) -> dict[str, ResearchWhitelistStandard]:
    """A prepared workspace's list is read again from the indexes it was approved from."""
    approved = record.active_candidate_manifest_document
    if approved is None:
        return {}
    return list_named(bootstrap_from_candidate_manifest_document(approved).standard)


def _companies(bootstrap: CurrentUniverseBootstrap) -> dict[str, str]:
    """The name of each company of a list, by its ticker."""
    return {
        one.symbol: one.source_memberships[0].company_name if one.source_memberships else ""
        for one in bootstrap.source_manifest.candidates
    }


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


SOURCE_FAILURE_RETRY_DELAY = timedelta(minutes=5)


def source_verification_failed(
    last_checked_at: datetime | None, failed_at: datetime | None
) -> bool:
    """Compare the latest failed source check against the latest successful check.

    Args:
        last_checked_at: Last successful source verification clock, if any.
        failed_at: Last source verification failure clock, if any.

    Returns:
        Whether a failure exists and is later than any successful verification.
    """
    return failed_at is not None and (
        last_checked_at is None or _utc(failed_at) > _utc(last_checked_at)
    )


def source_check_due(
    last_checked_at: datetime | None,
    observed_at: datetime,
    *,
    reference_session: date,
    failed_at: datetime | None = None,
    operation_started_at: datetime | None = None,
) -> bool:
    """Whether the membership source has yet to be observed for a session.

    This decides whether another explicit check is needed, not when its result
    was knowable. A fresh check during historical catch-up does not establish
    historical membership. Market Data records checks separately from member
    changes and resolves their effective sessions against the exchange clocks.
    The reference is already an exchange session date.
    """
    # A failed check is never a successful observation. The operation may
    # finish with a disclosed last-known roster, then retry on a bounded clock.
    if source_verification_failed(last_checked_at, failed_at):
        assert failed_at is not None
        if _utc(observed_at) < _utc(failed_at) + SOURCE_FAILURE_RETRY_DELAY or (
            operation_started_at is not None and _utc(failed_at) >= _utc(operation_started_at)
        ):
            return False
    return (
        last_checked_at is None
        or us_exchange_session_day(_utc(last_checked_at)) < reference_session
    )


def _transition_id(
    *,
    market_profile_id: str,
    prior_manifest_revision: str | None,
    fingerprint: str,
    additions: tuple[str, ...],
    removals: tuple[str, ...],
) -> str:
    payload = "|".join(
        (
            market_profile_id,
            prior_manifest_revision or "",
            fingerprint,
            ",".join(additions),
            ",".join(removals),
            "workspace-readiness-manifest-transition",
        )
    )
    return tagged_blake3(identity_blake3(payload.encode("utf-8")))


def daily_source_ready_at(session_close: datetime) -> datetime:
    """One operational provider-finality rule for readiness and scheduled checks."""
    if session_close.tzinfo is None or session_close.utcoffset() is None:
        raise ValueError("workspace_readiness.session_close_timestamp_not_timezone_aware")
    return session_close + timedelta(hours=2)


def us_exchange_session_day(observed_at: datetime) -> date:
    """The New York session day this instant falls on, whatever the clock's own zone; on a day
    without a session, the last one before it."""
    day: date = us_session_day_window(observed_at)[0].date()
    return day


def latest_settled_us_session(observed_at: datetime) -> date:
    """Return the latest common session whose Yahoo daily bar has settled.

    Exchange close is not provider finality.  Live dogfood showed a mixed
    cohort for roughly the first half hour after close and same-session bar
    revisions on the next pull.  A two-hour operational delay keeps that
    provider instability out of canonical daily data without sleeping or
    asking an Agent to reinterpret partial market truth.
    """

    day = us_exchange_session_day(observed_at)
    schedule = materialize_calendar_schedule(
        ("XNAS", "XNYS"),
        start=day - timedelta(days=14),
        end=day,
        as_of_timestamp=observed_at,
    )
    calendar_count_by_session: dict[date, int] = {}
    for row in schedule.to_pylist():
        if daily_source_ready_at(row["session_close_timestamp"]) > observed_at:
            continue
        session = row["session_date"]
        calendar_count_by_session[session] = calendar_count_by_session.get(session, 0) + 1
    shared_sessions = [
        session for session, count in calendar_count_by_session.items() if count == 2
    ]
    if not shared_sessions:
        raise ValueError("could not resolve a common XNAS/XNYS as-of session")
    return max(shared_sessions)


def latest_settled_session(observed_at: datetime, *, of: Market | None = None) -> date:
    """The latest source-ready close on the chosen strategy's calendar."""
    if of is None:
        return latest_settled_us_session(observed_at)
    day = observed_at.astimezone(of.zone).date()
    settled: date = max(
        clock.day
        for clock in session_clocks(of, day - timedelta(days=14), day)
        if daily_source_ready_at(clock.closes) <= observed_at
    )
    return settled


@dataclass
class WorkspaceReadinessGate:
    """A concrete pre-Front-Desk gate; it is intentionally not a generic base."""

    market_data: MarketDataRepository
    feature_state: FeatureStateRepository
    panel_state: PanelStateRepository
    profile_path: Path
    provider: MarketDataProvider
    source_loader: SourceLoader = discover_current_universe_candidates
    """The universe membership source, held like ``provider`` as composition state.

    Both are network edges, and only the composition root knows which one a
    deployment should use. Leaving this as a per-call default made the loader
    unreachable from callers that own the gate rather than the call, so a
    scheduled assessment always fell back to the live network fetch.
    """
    index_rule: IndexRule | None = None
    """What takes an index's own changes without asking; without it every change is asked."""

    _profile_id: InitVar[str | None] = None
    venue: Market | None = None

    def __post_init__(self, _profile_id: str | None) -> None:
        """Resolve the installed profile and the candidate Data requalification owner."""
        self.profile_path = Path(self.profile_path)
        self.market_profile_id = _profile_id or current_index_profile_id(self.profile_path)
        self.candidate_data = CandidateDataRequalification(
            market_data=self.market_data,
            market_profile_id=self.market_profile_id,
            profile_path=self.profile_path,
            provider=self.provider,
            readiness_record=self._require_record,
            research_history_start=self._inherited_history_start,
        )

    def assess(
        self, *, observed_at: datetime, target_session: date | None = None
    ) -> WorkspaceReadinessDecision:
        """Read local readiness only: no acquisition, proposal or state migration.

        An overdue membership check is work to request, not permission to fetch
        from a page read or to call the prior manifest current. The check is
        due for ``target_session`` when one is being updated, else for the
        latest settled session at ``observed_at``.
        """
        record = self.market_data.readiness.load(self.market_profile_id)
        if record is None:
            return WorkspaceReadinessDecision(WorkspaceReadinessStatus.INITIALIZATION_REQUIRED)
        if record.status == WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value:
            return WorkspaceReadinessDecision(WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS)
        if record.status == WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING.value:
            return self._pending_decision(record)
        if self._is_source_check_due(record, _utc(observed_at), target_session=target_session):
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.SOURCE_CHECK_REQUIRED,
                failure_code="workspace_readiness.source_check_due",
            )
        return self._ready_or_blocked(record)

    def list_seen_at(self) -> datetime | None:
        """When the list was last read from its index; a change it found stands since then."""
        record = self.market_data.readiness.load(self.market_profile_id)
        return None if record is None else record.last_checked_at

    def refresh_sources_if_due(
        self,
        *,
        observed_at: datetime,
        source_loader: SourceLoader | None = None,
        before_fetch: Callable[[], object] | None = None,
        target_session: date | None = None,
        operation_started_at: datetime | None = None,
    ) -> WorkspaceReadinessDecision:
        """Explicit update command; unchanged consent gates still own activation.

        The source load is this command's network edge; ``before_fetch`` is
        called right before it so a caller can release whatever it retained
        for the rest of its own preflight. It is not called when no check is
        due.
        """
        loader = source_loader if source_loader is not None else self.source_loader
        now = _utc(observed_at)
        record = self.market_data.readiness.load(self.market_profile_id)
        if record is None:
            return WorkspaceReadinessDecision(WorkspaceReadinessStatus.INITIALIZATION_REQUIRED)
        if record.status == WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value:
            return WorkspaceReadinessDecision(WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS)
        if record.status == WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING.value:
            return self._pending_decision(record)
        if not self._is_source_check_due(
            record, now, target_session=target_session, operation_started_at=operation_started_at
        ):
            return self._ready_or_blocked(record, persist_transition=True)
        if before_fetch is not None:
            before_fetch()
        try:
            bootstrap = loader(observed_at=now, **_own_list(record))
        except Exception:
            retained = self._carry_forward_source(record, observed_at=now)
            if retained is not None:
                return retained
            self._save(
                record,
                status=WorkspaceReadinessStatus.SOURCE_VERIFICATION_BLOCKED,
                failure_code="workspace_readiness.source_verification_failed",
                observed_at=now,
            )
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.SOURCE_VERIFICATION_BLOCKED,
                failure_code="workspace_readiness.source_verification_failed",
            )
        fingerprint = membership_fingerprint(bootstrap.source_manifest)
        self.market_data.record_universe_source_observation(
            UniverseSourceObservation(
                market_profile_id=self.market_profile_id,
                observed_at=now,
                previous_observed_at=(
                    _utc(record.last_checked_at) if record.last_checked_at is not None else None
                ),
                candidate_membership_hash=fingerprint,
                source_identity_hash=bootstrap.source_manifest.content_hash,
                first_eligible_session=membership_effective_session(
                    observed_at=now,
                    decided_at=now,
                    not_before=now.date() - timedelta(days=2),
                ),
            )
        )
        if fingerprint == record.active_membership_fingerprint:
            self.market_data.keep_waiting_list(self.market_profile_id, None, observed_at=now)
            self._save(
                record,
                status=(
                    WorkspaceReadinessStatus.FEATURE_BUILDING
                    if record.status == WorkspaceReadinessStatus.FEATURE_BUILDING.value
                    else WorkspaceReadinessStatus.RESEARCH_READY
                ),
                last_checked_at=now,
                failure_code=None,
                observed_at=now,
            )
            return self._ready_or_blocked(self._require_record(), persist_transition=True)
        return self._read_change(record, bootstrap, observed_at=now)

    def _read_change(
        self,
        record: WorkspaceReadinessRecord,
        bootstrap: CurrentUniverseBootstrap,
        *,
        observed_at: datetime,
    ) -> WorkspaceReadinessDecision:
        """A list that differs from the approved one: asked, unless no company joins or leaves, or
        the person's yes covers it and the rule does not leave it to them. Until it is taken the
        approved list stays in use."""
        if (document := record.active_candidate_manifest_document) is None:
            raise ValueError("active candidate manifest is missing")
        days, rule = self._days_read(record.active_membership_fingerprint), self.index_rule
        judged = judge(
            _companies(bootstrap_from_candidate_manifest_document(document)),
            _companies(bootstrap),
            days,
            (lambda: None) if rule is None else rule.listed,
            covered=rule is not None and rule.yes() is not None,
        )
        if judged.verdict == "ASK":
            self.market_data.keep_waiting_list(
                self.market_profile_id, None, observed_at=observed_at
            )
            asked = self._propose_manifest_refresh(
                record, bootstrap=bootstrap, observed_at=observed_at, renamed=judged.renamed
            )
            return replace(asked, judged=judged)
        alike = tuple(
            day.session
            for day in takewhile(lambda one: one.fingerprint == days[-1].fingerprint, days[::-1])
        )[::-1]
        waiting = WaitingUniverseList(
            document=candidate_manifest_document(bootstrap.source_manifest),
            read_on=alike,
            settled=judged.verdict == "TAKE",
        )
        self.market_data.keep_waiting_list(self.market_profile_id, waiting, observed_at=observed_at)
        kept = self._save(
            record,
            status=(
                WorkspaceReadinessStatus.FEATURE_BUILDING
                if record.status == WorkspaceReadinessStatus.FEATURE_BUILDING.value
                else WorkspaceReadinessStatus.RESEARCH_READY
            ),
            last_checked_at=observed_at,
            failure_code=None,
            observed_at=observed_at,
        )
        return replace(
            self._ready_or_blocked(kept, persist_transition=True), change=self.index_change()
        )

    def _days_read(self, approved: str | None) -> tuple[Reading, ...]:
        """What each trading day read since the approved list was last read, the newest last."""
        newest: dict[date, Reading] = {}
        for one in self.market_data.universe_source_observations(self.market_profile_id):
            if one.candidate_membership_hash == approved:
                break
            session = us_exchange_session_day(one.observed_at)
            newest.setdefault(session, Reading(session, one.candidate_membership_hash))
        return tuple(newest[session] for session in sorted(newest))

    def index_change(self) -> IndexChange | None:
        """The index's own change that waits or that the next update takes, while the yes that
        covers it stands, where it needs one; a local read."""
        waiting = self.market_data.waiting_list(self.market_profile_id)
        if waiting is None:
            return None
        record = self._require_record()
        if record.status not in {
            WorkspaceReadinessStatus.RESEARCH_READY.value,
            WorkspaceReadinessStatus.FEATURE_BUILDING.value,
        }:
            return None
        document = record.active_candidate_manifest_document
        if document is None:
            return None
        bootstrap = bootstrap_from_candidate_manifest_document(waiting.document)
        proposal = self._pending_proposal(record, bootstrap)
        rule, moves = self.index_rule, bool(proposal.additions or proposal.removals)
        yes = rule.yes() if rule is not None and moves else None
        if moves and yes is None:
            return None
        approved = bootstrap_from_candidate_manifest_document(document)
        named = _companies(approved) | _companies(bootstrap)
        return IndexChange(
            proposal=proposal,
            document=waiting.document,
            read_on=waiting.read_on,
            settled=waiting.settled,
            yes=yes,
            names={one: named[one] for one in (*proposal.additions, *proposal.removals)},
        )

    def take_index_change(
        self, transition_id: str, *, observed_at: datetime
    ) -> WorkspaceReadinessDecision | None:
        """Hand a settled change to the onboarding a person's yes hands it to, and None where it
        is no longer the one that was planned."""
        change = self.index_change()
        if change is None or not change.settled or change.proposal.transition_id != transition_id:
            return None
        decision = self._propose_manifest_refresh(
            self._require_record(),
            bootstrap=bootstrap_from_candidate_manifest_document(change.document),
            observed_at=observed_at,
        )
        self.market_data.keep_waiting_list(self.market_profile_id, None, observed_at=observed_at)
        return decision

    def _carry_forward_source(
        self,
        record: WorkspaceReadinessRecord,
        *,
        observed_at: datetime,
    ) -> WorkspaceReadinessDecision | None:
        """Retain verified approval, never invent a source observation or membership."""
        if record.active_candidate_manifest_document is None or record.active_manifest_id is None:
            return None
        approved = bootstrap_from_candidate_manifest_document(
            record.active_candidate_manifest_document
        )
        manifest = self._active_manifest(record)
        if membership_fingerprint(
            approved.source_manifest
        ) != record.active_membership_fingerprint or (
            {item.symbol for item in manifest.listings} - set(approved.candidate_symbols)
        ):
            return None
        updated = self._save(
            record,
            status=(
                WorkspaceReadinessStatus.FEATURE_BUILDING
                if record.status == "FEATURE_BUILDING"
                else WorkspaceReadinessStatus.RESEARCH_READY
            ),
            observed_at=observed_at,
            source_check_failed_at=observed_at,
        )
        return self._ready_or_blocked(updated, persist_transition=True)

    def plan_feature_candidate_recheck(
        self, *, observed_at: datetime
    ) -> FeatureCandidateRecheck | None:
        """Read due Feature/Sector prerequisites without fetching or admitting a roster."""
        record = self.market_data.readiness.load(self.market_profile_id)
        parent = self.market_data.source_admission_manifest(
            market_profile_id=self.market_profile_id
        )
        if record is None or record.active_manifest_id is None or parent is None:
            return None
        if self.market_data.universe_bootstrap(self.market_profile_id) is None:
            return None
        current = self._active_manifest(record)
        existing = {item.listing_id for item in current.listings}
        raw_qualified = {item.listing_id for item in parent.listings}
        _, session_end = us_session_day_window(_utc(observed_at))
        due = tuple(
            sorted(
                {
                    item.listing_id
                    for domain in FEATURE_QUALIFICATION_DOMAINS
                    for item in self.panel_state.active_listing_quarantines(
                        parent.revision_sha256,
                        include_profile_history=True,
                        qualification_domain=domain,
                    )
                    if item.listing_id in raw_qualified - existing
                    and item.recheck_after_at < session_end
                }
            )
        )
        if not due:
            return None
        # Revisit the source root's pending batch when a Feature prerequisite is due.
        # Keep that existing root (and its admission lineage), not a new working
        # manifest which pretends preparation itself was a qualification.
        scope = FeatureCandidateRecheck(
            parent.revision_sha256, tuple(sorted(raw_qualified - existing))
        )
        self.resolve_feature_candidate_recheck(scope, prior_revision=current.revision_sha256)
        return scope

    def resolve_feature_candidate_recheck(
        self,
        scope: FeatureCandidateRecheck,
        *,
        prior_revision: str,
        data_recheck: CandidateDataRecheck | None = None,
        target_session: date | None = None,
    ) -> UniverseManifest:
        """The exact prepared scope must still belong to the approved source.

        The scope was planned against the source parent of its day. The one
        way that parent may have moved for the same request is the request's
        own raw retry admitting candidates under its recorded transition
        (``data_recheck`` names it; ``CandidateDataRequalification.activated_transition``
        answers it): the scope then resolves across that transition -- its
        planned parent must be the transition's prior, the current parent the
        transition's next, the fingerprint the approved source's, and the
        listings the transition admitted are the retry's own -- and the same
        range rules hold on the successor: the scope names no prior member
        and no admitted candidate, and prior members, the scope and the
        admitted candidates are exactly the parent. Any other move of the
        source refuses by name; nothing here widens a scope.
        """
        record = self._require_record()
        parent = self.market_data.source_admission_manifest(
            market_profile_id=self.market_profile_id
        )
        if parent is None or record.active_candidate_manifest_document is None:
            raise ValueError("workspace_maintenance.candidate_recheck_source_changed")
        parent_ids = {item.listing_id for item in parent.listings}
        admitted_ids: set[str] = set()
        if parent.revision_sha256 != scope.parent_manifest_revision:
            transition = (
                self.candidate_data.activated_transition(
                    data_recheck, target_session=target_session
                )
                if data_recheck is not None and target_session is not None
                else None
            )
            if (
                transition is None
                or data_recheck is None
                or data_recheck.qualified_parent_revision != scope.parent_manifest_revision
                or transition.market_profile_id != self.market_profile_id
                or transition.prior_manifest_revision != scope.parent_manifest_revision
                or transition.next_manifest_revision != parent.revision_sha256
                or transition.membership_fingerprint != record.active_membership_fingerprint
                or transition.removals
            ):
                raise ValueError("workspace_maintenance.candidate_recheck_source_changed")
            admitted_symbols = set(transition.additions)
            admitted_ids = {
                item.listing_id for item in parent.listings if item.symbol in admitted_symbols
            }
            if len(admitted_ids) != len(admitted_symbols) or not admitted_ids <= set(
                data_recheck.listing_ids
            ):
                raise ValueError("workspace_maintenance.candidate_recheck_source_changed")
        approved = bootstrap_from_candidate_manifest_document(
            record.active_candidate_manifest_document
        )
        prior = self.market_data.load_universe_manifest_revision(prior_revision)
        prior_ids = {item.listing_id for item in prior.listings}
        if (
            parent.profile.market_profile_id != self.market_profile_id
            or prior.profile != parent.profile
            or parent.membership_fingerprint != record.active_membership_fingerprint
            or membership_fingerprint(approved.source_manifest)
            != record.active_membership_fingerprint
            or {item.symbol for item in parent.listings} - set(approved.candidate_symbols)
            or set(scope.listing_ids) & prior_ids
        ):
            raise ValueError("workspace_maintenance.candidate_recheck_source_changed")
        if (
            set(scope.listing_ids) & admitted_ids
            or prior_ids | set(scope.listing_ids) | admitted_ids != parent_ids
        ):
            raise ValueError("workspace_maintenance.candidate_recheck_scope_invalid")
        return parent

    def start_approved_onboarding(
        self,
        consent: WorkspaceReadinessConsent,
        *,
        source_loader: SourceLoader | None = None,
        target_session: date | None = None,
    ) -> ReadinessOnboarding:
        """Create a data task only after host-owned approval has been verified."""
        loader = source_loader if source_loader is not None else self.source_loader
        now = _utc(consent.approved_at)
        if consent.market_profile_id != self.market_profile_id:
            raise ValueError("workspace readiness consent targets another market profile")
        record = self.market_data.readiness.load(self.market_profile_id)
        if record is None:
            if consent.action is not WorkspaceConsentAction.INITIALIZE:
                raise ValueError("initial workspace requires initialization consent")
            bootstrap = loader(observed_at=now)
            proposal = self._initial_proposal(bootstrap)
            inherited_listing_ids: tuple[str, ...] = ()
        elif (
            self.venue is not None
            and record.active_manifest_id is not None
            and (
                consent.action is WorkspaceConsentAction.REFRESH_MANIFEST
                and record.status != WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING.value
            )
        ):
            bootstrap = loader(observed_at=now)
            asked = self._propose_manifest_refresh(record, bootstrap=bootstrap, observed_at=now)
            assert asked.proposal is not None
            proposal = asked.proposal
            inherited_listing_ids = self._inherited_listing_ids(record, bootstrap)
        else:
            if (
                record.status != WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING.value
                or consent.action is not WorkspaceConsentAction.REFRESH_MANIFEST
                or record.pending_candidate_manifest_document is None
                or record.pending_membership_fingerprint is None
            ):
                raise ValueError("workspace readiness has no matching manifest-refresh approval")
            bootstrap = bootstrap_from_candidate_manifest_document(
                record.pending_candidate_manifest_document
            )
            proposal = self._pending_proposal(record, bootstrap)
            inherited_listing_ids = self._inherited_listing_ids(record, bootstrap)
        latest = latest_settled_session(now, of=self.venue)
        if target_session is not None and target_session > latest:
            raise ValueError("workspace_readiness.target_not_available_at_approval")
        qualification_start = (
            max(
                self._inherited_history_start(record),
                history_floor(target_session or latest, bootstrap.standard),
            )
            if record
            else None
        )
        runner = CurrentUniverseOnboarding(
            store=self.market_data,
            bootstrap=bootstrap,
            profile_path=self.profile_path,
            provider=self.provider,
            as_of_session=target_session or latest,
            history_start=qualification_start,
            retained_listing_ids=inherited_listing_ids,
            adjusted_tolerance=SHIPPED_PRECISION,
            rebase_agreement=(SHIPPED_REBASE_PRECISION, SHIPPED_REBASE_FLOOR),
        )
        self.market_data.bootstrap(runner.acquisition_manifest)
        # Persist the reconstructable Data task before exposing resumable
        # readiness. A crash between these writes re-admits the same task.
        runner.admit(observed_at=now)
        if record is None:
            self.market_data.record_manifest_transition(
                transition_id=proposal.transition_id,
                market_profile_id=self.market_profile_id,
                prior_manifest_revision=None,
                membership_fingerprint=proposal.membership_fingerprint,
                additions=proposal.additions,
                removals=proposal.removals,
                approved_at=now,
                created_at=now,
                approved_by=consent.authority(),
            )
        else:
            self.market_data.approve_manifest_transition(
                proposal.transition_id, approved_at=now, approved_by=consent.authority()
            )
        active_document = record.active_candidate_manifest_document if record else None
        active_fingerprint = record.active_membership_fingerprint if record else None
        active_manifest_id = record.active_manifest_id if record else None
        active_manifest_revision = record.active_manifest_revision if record else None
        self.market_data.readiness.save(
            market_profile_id=self.market_profile_id,
            status=WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value,
            active_manifest_id=active_manifest_id,
            active_manifest_revision=active_manifest_revision,
            active_membership_fingerprint=active_fingerprint,
            active_candidate_manifest_document=active_document,
            pending_membership_fingerprint=proposal.membership_fingerprint,
            pending_candidate_manifest_document=candidate_manifest_document(
                bootstrap.source_manifest
            ),
            last_checked_at=now,
            last_changed_at=(record.last_changed_at if record else None),
            failure_code=None,
            observed_at=now,
        )
        return ReadinessOnboarding(
            runner=runner, bootstrap=bootstrap, transition_id=proposal.transition_id
        )

    def resume_onboarding(self) -> ReadinessOnboarding:
        """Reconstruct the same durable onboarding task without a second consent."""
        record = self.market_data.readiness.load(self.market_profile_id)
        if (
            record is None
            or record.status != WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS.value
            or record.pending_candidate_manifest_document is None
        ):
            raise ValueError("workspace readiness has no resumable onboarding")
        persisted = self.market_data.resumable_current_universe_onboarding_input(
            market_profile_id=self.market_profile_id
        )
        if persisted is None:
            raise ValueError("workspace readiness onboarding has no resumable task input")
        _onboarding_id, document, history_start, as_of_session = persisted
        bootstrap = bootstrap_from_candidate_manifest_document(document)
        proposal = (
            self._initial_proposal(bootstrap)
            if record.active_manifest_id is None
            else self._pending_proposal(record, bootstrap)
        )
        return ReadinessOnboarding(
            runner=CurrentUniverseOnboarding(
                store=self.market_data,
                bootstrap=bootstrap,
                profile_path=self.profile_path,
                provider=self.provider,
                as_of_session=as_of_session,
                history_start=history_start,
                retained_listing_ids=self._inherited_listing_ids(record, bootstrap),
                adjusted_tolerance=SHIPPED_PRECISION,
                rebase_agreement=(SHIPPED_REBASE_PRECISION, SHIPPED_REBASE_FLOOR),
            ),
            bootstrap=bootstrap,
            transition_id=proposal.transition_id,
        )

    def complete_onboarding(
        self,
        onboarding: ReadinessOnboarding,
        outcome: CurrentUniverseOnboardingOutcome,
        *,
        observed_at: datetime,
    ) -> WorkspaceReadinessDecision:
        """Activate qualified candidates while preserving observed nominal incumbents."""
        now = _utc(observed_at)
        if outcome.status.value != "completed" or outcome.research_manifest is None:
            return WorkspaceReadinessDecision(WorkspaceReadinessStatus.ONBOARDING_IN_PROGRESS)
        proposed = outcome.research_manifest
        established = self.market_data.universe_bootstrap(self.market_profile_id)
        if established is not None:
            nominal = set(
                journal_members(
                    established, self.market_data.membership_events(self.market_profile_id)
                )
            )
            acquisition = build_current_index_acquisition_manifest(
                self.profile_path, onboarding.bootstrap
            )
            observed_ids = {item.listing_id for item in acquisition.listings}
            proposed_ids = {item.listing_id for item in proposed.listings}
            retained_ids = (nominal & observed_ids) | proposed_ids
            if retained_ids != proposed_ids:
                # Data failure is not index departure. Reuse Data's identity
                # resolver; do not fabricate bars or newly qualify these old members.
                listings = self.market_data.listing_scope(proposed, listing_ids=tuple(retained_ids))
                proposed = replace(
                    build_quality_filtered_research_manifest(
                        acquisition,
                        eligible_listing_ids=tuple(retained_ids),
                        qualification_obligations=proposed.obligations_for_derivation(),
                    ),
                    listings=tuple(sorted(listings, key=lambda item: item.symbol)),
                )
        fingerprint = membership_fingerprint(onboarding.bootstrap.source_manifest)
        record = self.market_data.readiness.load(self.market_profile_id)
        if record is not None and record.active_manifest_id is not None:
            active = self._active_manifest(record)
            active_ids = tuple(sorted(value.listing_id for value in active.listings))
            qualified_ids = tuple(sorted(value.listing_id for value in proposed.listings))
            if active_ids == qualified_ids:
                changed = self.market_data.record_source_change_without_active_set_change(
                    transition_id=onboarding.transition_id,
                    active_manifest=active,
                    membership_fingerprint=fingerprint,
                    candidate_manifest_document=candidate_manifest_document(
                        onboarding.bootstrap.source_manifest
                    ),
                    checked_at=now,
                    changed_at=now,
                )
                # The Panel of the same members still stands, and with it the research on it.
                ready = replace(changed, status=WorkspaceReadinessStatus.RESEARCH_READY.value)
                standing = self._ready_or_blocked(ready)
                if standing.status is WorkspaceReadinessStatus.RESEARCH_READY:
                    self._save(
                        changed, status=WorkspaceReadinessStatus.RESEARCH_READY, observed_at=now
                    )
                    return standing
                return WorkspaceReadinessDecision(
                    WorkspaceReadinessStatus.FEATURE_BUILDING,
                    manifest=active,
                )
        self.market_data.activate_workspace_manifest(
            transition_id=onboarding.transition_id,
            manifest=proposed,
            membership_fingerprint=fingerprint,
            candidate_manifest_document=candidate_manifest_document(
                onboarding.bootstrap.source_manifest
            ),
            checked_at=now,
            changed_at=now,
            within_activation=ResearchFoundationStateRepository.require_rebuild,
        )
        return WorkspaceReadinessDecision(
            WorkspaceReadinessStatus.FEATURE_BUILDING,
            manifest=proposed,
        )

    def _ready_or_blocked(
        self, record: WorkspaceReadinessRecord, *, persist_transition: bool = False
    ) -> WorkspaceReadinessDecision:
        if record.status == WorkspaceReadinessStatus.FEATURE_BUILDING.value:
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.FEATURE_BUILDING,
                manifest=self._active_manifest(record),
            )
        if record.status != WorkspaceReadinessStatus.RESEARCH_READY.value:
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.SOURCE_VERIFICATION_BLOCKED,
                failure_code=record.failure_code or "workspace_readiness.not_ready",
            )
        try:
            manifest = self._active_manifest(record)
            panel = self.panel_state.active_feature_panel(self.market_profile_id)
            snapshot = self.panel_state.feature_panel_snapshot_for_active(self.market_profile_id)
            reference = (self.venue or market(None)).reference
            spy_range = self.market_data.market_reference_raw_range(reference)
            spy_reference = self.feature_state.market_reference(reference)
            if (
                panel is None
                or str(panel["manifest_revision"]) != manifest.revision_sha256
                or snapshot is None
                or str(snapshot["manifest_revision"]) != manifest.revision_sha256
                or spy_reference is None
                or str(panel["spy_revision"]) != str(spy_reference["revision_hash"])
                or spy_range is None
                or spy_range[0] > panel["history_start"]
                or spy_range[1] < panel["as_of_session"]
            ):
                # Deterministic migration for older raw/action-only workspaces:
                # no panel/snapshot means no research-ready admission.
                if persist_transition:
                    self._save(
                        record,
                        status=WorkspaceReadinessStatus.FEATURE_BUILDING,
                        failure_code=None,
                        observed_at=_utc(record.updated_at),
                    )
                return WorkspaceReadinessDecision(
                    WorkspaceReadinessStatus.FEATURE_BUILDING,
                    manifest=manifest,
                )
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.RESEARCH_READY,
                manifest=manifest,
            )
        except ValueError:
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.SOURCE_VERIFICATION_BLOCKED,
                failure_code="workspace_readiness.active_manifest_missing",
            )

    def _pending_decision(self, record: WorkspaceReadinessRecord) -> WorkspaceReadinessDecision:
        if (
            record.pending_candidate_manifest_document is None
            or record.pending_membership_fingerprint is None
        ):
            return WorkspaceReadinessDecision(
                WorkspaceReadinessStatus.SOURCE_VERIFICATION_BLOCKED,
                failure_code="workspace_readiness.pending_manifest_missing",
            )
        bootstrap = bootstrap_from_candidate_manifest_document(
            record.pending_candidate_manifest_document
        )
        proposal = self._pending_proposal(record, bootstrap)
        return WorkspaceReadinessDecision(
            WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING,
            proposal=replace(proposal, renamed=self.market_data.renamed_in(proposal.transition_id)),
        )

    def _propose_manifest_refresh(
        self,
        record: WorkspaceReadinessRecord,
        *,
        bootstrap: CurrentUniverseBootstrap,
        observed_at: datetime,
        renamed: tuple[tuple[str, str], ...] = (),
    ) -> WorkspaceReadinessDecision:
        proposal = replace(self._pending_proposal(record, bootstrap), renamed=renamed)
        self.market_data.bootstrap(self._active_manifest(record))
        self.market_data.record_manifest_transition(
            transition_id=proposal.transition_id,
            market_profile_id=self.market_profile_id,
            prior_manifest_revision=record.active_manifest_revision,
            membership_fingerprint=proposal.membership_fingerprint,
            additions=proposal.additions,
            removals=proposal.removals,
            approved_at=None,
            created_at=observed_at,
            renamed=renamed,
        )
        self._save(
            record,
            status=WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING,
            pending_membership_fingerprint=proposal.membership_fingerprint,
            pending_candidate_manifest_document=candidate_manifest_document(
                bootstrap.source_manifest
            ),
            last_checked_at=observed_at,
            failure_code=None,
            observed_at=observed_at,
        )
        return WorkspaceReadinessDecision(
            WorkspaceReadinessStatus.MANIFEST_UPDATE_PENDING,
            proposal=proposal,
        )

    def _initial_proposal(self, bootstrap: CurrentUniverseBootstrap) -> ManifestRefreshProposal:
        additions = bootstrap.candidate_symbols
        fingerprint = membership_fingerprint(bootstrap.source_manifest)
        return ManifestRefreshProposal(
            transition_id=_transition_id(
                market_profile_id=self.market_profile_id,
                prior_manifest_revision=None,
                fingerprint=fingerprint,
                additions=additions,
                removals=(),
            ),
            additions=additions,
            removals=(),
            membership_fingerprint=fingerprint,
        )

    def _pending_proposal(
        self, record: WorkspaceReadinessRecord, bootstrap: CurrentUniverseBootstrap
    ) -> ManifestRefreshProposal:
        if record.active_candidate_manifest_document is None:
            raise ValueError("active candidate manifest is missing")
        previous = bootstrap_from_candidate_manifest_document(
            record.active_candidate_manifest_document
        )
        additions = tuple(
            sorted(set(bootstrap.candidate_symbols) - set(previous.candidate_symbols))
        )
        removals = tuple(sorted(set(previous.candidate_symbols) - set(bootstrap.candidate_symbols)))
        fingerprint = membership_fingerprint(bootstrap.source_manifest)
        return ManifestRefreshProposal(
            transition_id=_transition_id(
                market_profile_id=self.market_profile_id,
                prior_manifest_revision=record.active_manifest_revision,
                fingerprint=fingerprint,
                additions=additions,
                removals=removals,
            ),
            additions=additions,
            removals=removals,
            membership_fingerprint=fingerprint,
        )

    def _active_manifest(self, record: WorkspaceReadinessRecord) -> UniverseManifest:
        if record.active_manifest_id is None:
            raise ValueError("workspace has no active manifest")
        manifest = self.market_data.load_universe_manifest(record.active_manifest_id)
        if manifest.revision_sha256 != record.active_manifest_revision:
            raise ValueError("workspace active manifest revision does not match readiness record")
        return manifest

    def _inherited_listing_ids(
        self, record: WorkspaceReadinessRecord, bootstrap: CurrentUniverseBootstrap
    ) -> tuple[str, ...]:
        if record.active_manifest_id is None:
            return ()
        active = self._active_manifest(record)
        active_symbols = {listing.symbol for listing in active.listings}
        acquisition = build_current_index_acquisition_manifest(self.profile_path, bootstrap)
        return tuple(
            listing.listing_id
            for listing in acquisition.listings
            if listing.symbol in active_symbols
        )

    def _inherited_history_start(self, record: WorkspaceReadinessRecord) -> date:
        """Preserve the verified Research History Window across membership revisions."""

        panel = self.panel_state.active_feature_panel(self.market_profile_id)
        if panel is not None and panel.get("history_start") is not None:
            value = panel["history_start"]
            return value if isinstance(value, date) else date.fromisoformat(str(value))
        if record.active_manifest_id is None:
            raise ValueError("workspace membership revision has no inherited history authority")
        active = self._active_manifest(record)
        raw_range = self.market_data.manifest_raw_range(active)
        if raw_range is None:
            raise ValueError("workspace membership revision has no reusable history")
        start: date = raw_range[0]
        return start

    def _is_source_check_due(
        self,
        record: WorkspaceReadinessRecord,
        now: datetime,
        *,
        target_session: date | None = None,
        operation_started_at: datetime | None = None,
    ) -> bool:
        if self.venue is not None:
            return False  # A person's named list does not follow an index's membership.
        reference = target_session if target_session is not None else latest_settled_us_session(now)
        return source_check_due(
            record.last_checked_at,
            now,
            reference_session=reference,
            failed_at=record.source_check_failed_at,
            operation_started_at=operation_started_at,
        )

    def _save(
        self,
        record: WorkspaceReadinessRecord,
        *,
        status: WorkspaceReadinessStatus,
        observed_at: datetime,
        active_manifest_id: str | None = None,
        active_manifest_revision: str | None = None,
        active_membership_fingerprint: str | None = None,
        active_candidate_manifest_document: dict[str, object] | None = None,
        pending_membership_fingerprint: str | None = None,
        pending_candidate_manifest_document: dict[str, object] | None = None,
        last_checked_at: datetime | None = None,
        last_changed_at: datetime | None = None,
        failure_code: str | None = None,
        source_check_failed_at: datetime | None = None,
    ) -> WorkspaceReadinessRecord:
        return self.market_data.readiness.save(
            market_profile_id=self.market_profile_id,
            status=status.value,
            active_manifest_id=(
                active_manifest_id if active_manifest_id is not None else record.active_manifest_id
            ),
            active_manifest_revision=(
                active_manifest_revision
                if active_manifest_revision is not None
                else record.active_manifest_revision
            ),
            active_membership_fingerprint=(
                active_membership_fingerprint
                if active_membership_fingerprint is not None
                else record.active_membership_fingerprint
            ),
            active_candidate_manifest_document=(
                active_candidate_manifest_document
                if active_candidate_manifest_document is not None
                else record.active_candidate_manifest_document
            ),
            pending_membership_fingerprint=pending_membership_fingerprint,
            pending_candidate_manifest_document=pending_candidate_manifest_document,
            last_checked_at=last_checked_at
            if last_checked_at is not None
            else record.last_checked_at,
            last_changed_at=last_changed_at
            if last_changed_at is not None
            else record.last_changed_at,
            failure_code=failure_code,
            observed_at=observed_at,
            source_check_failed_at=source_check_failed_at,
        )

    def _require_record(self) -> WorkspaceReadinessRecord:
        record = self.market_data.readiness.load(self.market_profile_id)
        if record is None:
            raise AssertionError("workspace readiness write was not durable")
        return record
