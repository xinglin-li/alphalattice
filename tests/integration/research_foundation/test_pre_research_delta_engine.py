from __future__ import annotations

# The ignored case adds playpen/src explicitly.
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.control.workspace_runtime.mutation_gate import WorkspaceMutationGate
from alphalattice.foundation.market_data_ops.returns.semantic_revisions import (
    AdjustedReturnSemanticDelta,
    AdjustedReturnSemanticRevision,
)
from alphalattice.foundation.research_foundation.runtime.delta import (
    ListingDataDeltaKind,
    ObservedPreResearchCandidateSnapshot,
    PanelDeltaDisposition,
    PreResearchCasError,
    PreResearchHeadStore,
    PreResearchListingObservation,
    PreResearchQuarantine,
    PreResearchRevisionDisposition,
    PreResearchStorageEvidence,
    QuarantineReason,
    build_candidate_snapshot,
    build_verified_head,
    compile_update_plan,
    compute_observed_delta,
    confirm_update_plan,
    stage_qualified_delta,
)
from alphalattice.foundation.research_foundation.runtime.delta_service import (
    PRE_RESEARCH_DELTA_POLICY_HASHES,
    PreResearchDeltaService,
)
from alphalattice.kernel.identity import blake3_filename

PLAYPEN_ROOT = Path(__file__).resolve().parents[3]

NOW = datetime(2026, 8, 6, 15, 0, tzinfo=UTC)


def _head(
    *,
    listings: tuple[str, ...] = ("a", "b"),
    source_listings: tuple[str, ...] | None = None,
    marker: str = "m",
    candidate: ObservedPreResearchCandidateSnapshot | None = None,
):
    source_listings = source_listings or listings
    return build_verified_head(
        kind="VerifiedPreResearchHead",
        market_profile_id="us-current",
        manifest_revision=canonical_hash(["manifest", marker]),
        source_revision=canonical_hash(["source", marker])
        if candidate is None
        else candidate.source_revision,
        membership_fingerprint=canonical_hash(source_listings)
        if candidate is None
        else candidate.source_membership_fingerprint,
        ordered_source_candidate_listing_ids=source_listings
        if candidate is None
        else candidate.ordered_candidate_listing_ids,
        ordered_listing_ids=listings,
        listing_set_hash=canonical_hash(listings),
        research_history_start=date(2016, 8, 1),
        target_market_session=date(2026, 7, 31),
        sector_revision=canonical_hash(["sector", marker]),
        catalog_hash=canonical_hash("catalog"),
        panel_snapshot_hash=canonical_hash(["panel", marker]),
        factor_screening_result_hash=canonical_hash(["screening", marker]),
        factor_candidate_slate_hash=canonical_hash(["slate", marker]),
        research_desk_factor_input_hash=canonical_hash(["input", marker]),
        causal_execution_outcome_snapshot_hash=canonical_hash(["causal", marker]),
        research_foundation_hash=canonical_hash(["foundation", marker]),
        research_foundation_marker_hash=canonical_hash(["foundation-marker", marker]),
        ordered_factor_ids=("factor_a", "factor_b"),
        data_state_hash=canonical_hash(["data", marker]),
        validity_class="CURRENT_UNIVERSE_RESEARCH_ONLY",
        is_point_in_time_historical=False,
        verified_at=NOW,
    )


def _candidate(
    head,
    *,
    listings: tuple[str, ...] | None = None,
    observations: tuple[PreResearchListingObservation, ...] | None = None,
    source_revision: str | None = None,
    policy_hashes: tuple[str, ...] = (canonical_hash("policy"),),
) -> ObservedPreResearchCandidateSnapshot:
    members = listings or head.ordered_listing_ids
    if observations is None:
        observations = tuple(
            PreResearchListingObservation(
                listing_id=value,
                source_member=True,
                local_history_start=head.research_history_start,
                local_history_end=date(2026, 7, 31),
                data_state_hash=canonical_hash([value, "data"]),
            )
            for value in sorted(members)
        )
    return build_candidate_snapshot(
        kind="ObservedPreResearchCandidateSnapshot",
        market_profile_id=head.market_profile_id,
        base_head_hash=head.head_hash,
        source_revision=source_revision or head.source_revision,
        source_membership_fingerprint=canonical_hash(members),
        target_market_session=date(2026, 7, 31),
        research_history_start=head.research_history_start,
        ordered_candidate_listing_ids=members,
        listing_observations=observations,
        sector_revision=head.sector_revision,
        policy_hashes=policy_hashes,
        observed_at=NOW,
    )


def _storage() -> PreResearchStorageEvidence:
    return PreResearchStorageEvidence(
        compressed_bytes=100,
        uncompressed_bytes=1000,
        chunk_count=2,
        newly_written_chunks=1,
        content_reused_chunks=1,
        cumulative_reachable_panel_bytes=5000,
        reachability_class="HEAD",
    )


def test_empty_and_noop_delta_are_explicit() -> None:
    head = _head()
    noop = compute_observed_delta(head=head, candidate=_candidate(head))
    assert noop.revision_disposition is PreResearchRevisionDisposition.NOOP
    assert noop.panel_disposition is PanelDeltaDisposition.NOOP
    assert {value.kind for value in noop.listing_deltas} == {ListingDataDeltaKind.UNCHANGED}
    plan = compile_update_plan(delta=noop, policy_hashes=(canonical_hash("policy"),))
    assert plan.operations == ()
    assert not plan.user_confirmation_required

    initial = build_candidate_snapshot(
        kind="ObservedPreResearchCandidateSnapshot",
        market_profile_id="us-current",
        base_head_hash=None,
        source_revision=canonical_hash("initial-source"),
        source_membership_fingerprint=canonical_hash(("a",)),
        target_market_session=date(2026, 7, 31),
        research_history_start=date(2016, 8, 1),
        ordered_candidate_listing_ids=("a",),
        listing_observations=(PreResearchListingObservation(listing_id="a", source_member=True),),
        sector_revision=None,
        policy_hashes=(canonical_hash("policy"),),
        observed_at=NOW,
    )
    delta = compute_observed_delta(head=None, candidate=initial)
    assert delta.revision_disposition is PreResearchRevisionDisposition.INITIALIZATION_REQUIRED
    assert compile_update_plan(
        delta=delta, policy_hashes=(canonical_hash("policy"),)
    ).user_confirmation_required


def test_membership_plan_scopes_provider_work_to_additions() -> None:
    head = _head()
    observations = (
        PreResearchListingObservation(
            listing_id="b",
            source_member=True,
            local_history_start=date(2016, 8, 1),
            local_history_end=date(2026, 7, 31),
        ),
        PreResearchListingObservation(listing_id="c", source_member=True),
    )
    candidate = _candidate(
        head, listings=("b", "c"), observations=observations, source_revision=canonical_hash("new")
    )
    delta = compute_observed_delta(head=head, candidate=candidate)
    assert delta.additions == ("c",)
    assert delta.removals == ("a",)
    assert delta.retained == ("b",)
    assert delta.revision_disposition is PreResearchRevisionDisposition.MEMBERSHIP_REVISION
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    assert plan.full_history_addition_listing_ids == ("c",)
    assert plan.bounded_retained_listing_ids == ()
    assert plan.removed_listing_ids == ("a",)
    assert plan.require_full_panel_rebuild
    assert plan.require_fixed_factor_screening


def test_short_history_addition_is_quarantined_without_moving_history_start() -> None:
    head = _head()
    observations = tuple(
        sorted(
            (
                *(_candidate(head).listing_observations),
                PreResearchListingObservation(
                    listing_id="c",
                    source_member=True,
                    local_history_start=date(2021, 1, 4),
                    local_history_end=date(2026, 7, 31),
                ),
            ),
            key=lambda value: value.listing_id,
        )
    )
    candidate = _candidate(head, listings=("a", "b", "c"), observations=observations)
    delta = compute_observed_delta(head=head, candidate=candidate)
    assert delta.research_history_start == head.research_history_start
    assert next(value for value in delta.listing_deltas if value.listing_id == "c").kind is (
        ListingDataDeltaKind.INSUFFICIENT_RESEARCH_HISTORY
    )
    staged = stage_qualified_delta(
        delta=delta,
        ordered_qualified_listing_ids=head.ordered_listing_ids,
        quarantines=(
            PreResearchQuarantine(
                listing_id="c",
                reason=QuarantineReason.INSUFFICIENT_RESEARCH_HISTORY,
                evidence_hash=canonical_hash("c-short"),
            ),
        ),
    )
    assert not staged.active_set_changed
    assert staged.revision_disposition is (
        PreResearchRevisionDisposition.SOURCE_CHANGED_ACTIVE_SET_UNCHANGED
    )


def test_removing_prior_quarantine_does_not_plan_active_universe_rebuild() -> None:
    head = _head(source_listings=("a", "b", "q"))
    candidate = _candidate(head, listings=("a", "b"), source_revision=canonical_hash("new"))

    delta = compute_observed_delta(head=head, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))

    assert delta.removals == ("q",)
    assert delta.revision_disposition is (
        PreResearchRevisionDisposition.SOURCE_CHANGED_ACTIVE_SET_UNCHANGED
    )
    assert delta.panel_disposition is PanelDeltaDisposition.NOOP
    assert plan.removed_listing_ids == ()
    assert not plan.require_full_panel_rebuild
    assert not plan.require_fixed_factor_screening
    assert not plan.user_confirmation_required


def test_correction_and_evidence_only_have_exact_dispositions() -> None:
    head = _head()
    correction_observations = (
        PreResearchListingObservation(
            listing_id="a",
            source_member=True,
            local_history_start=date(2016, 8, 1),
            local_history_end=date(2026, 7, 31),
            adjusted_return_semantic_delta=True,
        ),
        _candidate(head).listing_observations[1],
    )
    correction = compute_observed_delta(
        head=head, candidate=_candidate(head, observations=correction_observations)
    )
    assert correction.panel_disposition is PanelDeltaDisposition.SPARSE_REBUILD
    assert compile_update_plan(
        delta=correction, policy_hashes=(canonical_hash("policy"),)
    ).bounded_retained_listing_ids == ("a",)

    evidence_observations = (
        correction_observations[0].model_copy(
            update={
                "adjusted_return_semantic_delta": False,
                "evidence_only_delta": True,
            }
        ),
        correction_observations[1],
    )
    evidence = compute_observed_delta(
        head=head, candidate=_candidate(head, observations=evidence_observations)
    )
    assert evidence.revision_disposition is (
        PreResearchRevisionDisposition.SOURCE_CHANGED_ACTIVE_SET_UNCHANGED
    )
    assert evidence.panel_disposition is PanelDeltaDisposition.NOOP
    assert not compile_update_plan(
        delta=evidence, policy_hashes=(canonical_hash("policy"),)
    ).require_foundation_publication


def test_adjusted_revision_chain_drives_semantic_delta_without_manual_classification() -> None:
    head = _head().model_copy(
        update={
            "adjusted_return_revision_cursor": 0,
            "adjusted_return_revision_chain_hash": canonical_hash([]),
        }
    )
    head = build_verified_head(
        **head.model_dump(mode="python", exclude={"head_hash"}),
    )
    identities = (
        {
            "listing_id": "a",
            "changed_return_sessions": (date(2026, 7, 30),),
            "session_set_changed": False,
            "uniform_rescale": False,
        },
        {
            "listing_id": "b",
            "changed_return_sessions": (date(2026, 8, 3),),
            "session_set_changed": True,
            "uniform_rescale": False,
        },
    )
    deltas = tuple(
        AdjustedReturnSemanticDelta(**identity, semantic_hash=canonical_hash(identity))
        for identity in identities
    )
    revision = AdjustedReturnSemanticRevision(
        cursor=len(deltas),
        chain_hash=canonical_hash([value.semantic_hash for value in deltas]),
        deltas=deltas,
    )
    assert PreResearchDeltaService._adjusted_revision_delta_kinds(head=head, current=revision) == {
        "a": ListingDataDeltaKind.ADJUSTED_RETURN_CORRECTION,
        "b": ListingDataDeltaKind.TAIL_APPEND_REQUIRED,
    }
    assert PreResearchDeltaService._adjusted_revision_impacts(head=head, current=revision) == {
        "a": (ListingDataDeltaKind.ADJUSTED_RETURN_CORRECTION, (date(2026, 7, 30),)),
        "b": (ListingDataDeltaKind.TAIL_APPEND_REQUIRED, (date(2026, 8, 3),)),
    }
    # A late dividend back-adjusts a held session while the window appends the tail: a
    # correction. A held session alone has nothing outside the listing's history to explain
    # the set change (the coordinator's rule, `set_change_explained`).
    late = tuple(
        AdjustedReturnSemanticDelta(**identity, semantic_hash=canonical_hash(identity))
        for identity in (
            {
                "listing_id": listing,
                "changed_return_sessions": sessions,
                "session_set_changed": True,
                "uniform_rescale": False,
            }
            for listing, sessions in (
                ("c", (date(2026, 7, 30), date(2026, 8, 3))),
                ("d", (date(2026, 7, 30),)),
            )
        )
    )
    chained = AdjustedReturnSemanticRevision(
        cursor=len(late), chain_hash=canonical_hash([v.semantic_hash for v in late]), deltas=late
    )
    assert PreResearchDeltaService._adjusted_revision_delta_kinds(head=head, current=chained) == {
        "c": ListingDataDeltaKind.ADJUSTED_RETURN_CORRECTION,
        "d": ListingDataDeltaKind.BLOCKED_SOURCE_AMBIGUITY,
    }
    candidate = build_candidate_snapshot(
        **{
            **_candidate(head).model_dump(
                mode="python", exclude={"candidate_snapshot_hash", "observed_at"}
            ),
            "listing_observations": (
                _candidate(head)
                .listing_observations[0]
                .model_copy(
                    update={
                        "adjusted_return_semantic_delta": True,
                        "semantic_delta_kind": ListingDataDeltaKind.ADJUSTED_RETURN_CORRECTION,
                        "affected_factor_ids": ("momentum_21",),
                        "affected_sessions": (date(2026, 7, 30),),
                    }
                ),
                _candidate(head)
                .listing_observations[1]
                .model_copy(
                    update={
                        "semantic_delta_kind": ListingDataDeltaKind.TAIL_APPEND_REQUIRED,
                        "affected_factor_ids": ("momentum_21",),
                        "affected_sessions": (date(2026, 8, 3),),
                    }
                ),
            ),
            "adjusted_return_revision_cursor": revision.cursor,
            "adjusted_return_revision_chain_hash": revision.chain_hash,
            "observed_at": NOW,
        }
    )
    observed = compute_observed_delta(head=head, candidate=candidate)
    assert observed.base_adjusted_return_revision_cursor == 0
    assert observed.observed_adjusted_return_revision_cursor == 2
    assert observed.observed_adjusted_return_revision_chain_hash == revision.chain_hash
    assert observed.listing_deltas[0].affected_sessions == (date(2026, 7, 30),)
    assert observed.listing_deltas[1].kind is ListingDataDeltaKind.TAIL_APPEND_REQUIRED
    assert observed.listing_deltas[1].affected_sessions == (date(2026, 8, 3),)


def test_snapshot_identity_is_order_stable_for_sorted_observations() -> None:
    head = _head()
    candidate = _candidate(head)
    same = ObservedPreResearchCandidateSnapshot.model_validate(candidate.model_dump(mode="json"))
    assert same.candidate_snapshot_hash == candidate.candidate_snapshot_hash
    with pytest.raises(ValueError, match="sorted"):
        build_candidate_snapshot(
            **{
                **candidate.model_dump(mode="python", exclude={"candidate_snapshot_hash"}),
                "listing_observations": tuple(reversed(candidate.listing_observations)),
            }
        )


def test_semantic_replay_reuses_artifact_when_only_observation_clock_changes(tmp_path) -> None:
    head = _head()
    first = _candidate(head)
    values = {
        name: getattr(first, name)
        for name in type(first).model_fields
        if name not in {"candidate_snapshot_hash", "observed_at"}
    }
    replay = build_candidate_snapshot(
        **values,
        observed_at=NOW.replace(minute=NOW.minute + 1),
    )
    assert replay.candidate_snapshot_hash == first.candidate_snapshot_hash
    store = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=WorkspaceMutationGate())
    assert store.publish_candidate(first) == store.publish_candidate(replay)


def test_cas_does_not_overwrite_newer_head_and_freezes_confirmed_source(tmp_path) -> None:
    gate = WorkspaceMutationGate()
    store = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=gate)
    base = _head(marker="base")
    candidate = _candidate(base)
    delta = compute_observed_delta(head=base, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    staged = stage_qualified_delta(
        delta=delta,
        ordered_qualified_listing_ids=base.ordered_listing_ids,
        quarantines=(),
    )
    store.publish_candidate(candidate)
    store.publish_delta(delta)
    store.publish_plan(plan)
    store.publish_staged_delta(staged)
    restarted = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=gate)
    assert restarted.load_candidate(candidate.candidate_snapshot_hash) == candidate
    assert restarted.load_delta(delta.delta_hash) == delta
    assert restarted.load_plan(plan.update_plan_hash) == plan
    assert restarted.load_staged_delta(staged.staged_delta_hash) == staged
    first_marker = store.advance_head(
        expected_base_head_hash=None,
        next_head=base,
        candidate_snapshot_hash=candidate.candidate_snapshot_hash,
        delta_hash=delta.delta_hash,
        staged_delta_hash=staged.staged_delta_hash,
        update_plan_hash=plan.update_plan_hash,
        mandate_hash=None,
        child_hashes=(base.research_foundation_hash,),
        storage_evidence=_storage(),
        published_at=NOW,
    )
    assert store.current_head() == base

    newer = _head(marker="newer")
    next_marker = store.advance_head(
        expected_base_head_hash=base.head_hash,
        next_head=newer,
        candidate_snapshot_hash=candidate.candidate_snapshot_hash,
        delta_hash=delta.delta_hash,
        staged_delta_hash=staged.staged_delta_hash,
        update_plan_hash=plan.update_plan_hash,
        mandate_hash=None,
        child_hashes=(newer.research_foundation_hash,),
        storage_evidence=_storage(),
        published_at=NOW,
    )
    assert first_marker.marker_hash != next_marker.marker_hash
    with pytest.raises(PreResearchCasError, match="HEAD_COMPARE_AND_SWAP_FAILED"):
        store.advance_head(
            expected_base_head_hash=base.head_hash,
            next_head=_head(marker="stale-writer"),
            candidate_snapshot_hash=candidate.candidate_snapshot_hash,
            delta_hash=delta.delta_hash,
            staged_delta_hash=staged.staged_delta_hash,
            update_plan_hash=plan.update_plan_hash,
            mandate_hash=None,
            child_hashes=(),
            storage_evidence=_storage(),
            published_at=NOW,
        )
    assert store.current_head() == newer

    def fail_activation(_marker) -> None:
        raise RuntimeError("fixture activation failure")

    with pytest.raises(RuntimeError, match="fixture activation failure"):
        store.advance_head(
            expected_base_head_hash=newer.head_hash,
            next_head=_head(marker="callback-failure"),
            candidate_snapshot_hash=candidate.candidate_snapshot_hash,
            delta_hash=delta.delta_hash,
            staged_delta_hash=staged.staged_delta_hash,
            update_plan_hash=plan.update_plan_hash,
            mandate_hash=None,
            child_hashes=(),
            storage_evidence=_storage(),
            published_at=NOW,
            before_pointer_commit=fail_activation,
        )
    assert store.current_head() == newer

    later_source = _candidate(newer, source_revision=canonical_hash("later-source"))
    assert later_source.candidate_snapshot_hash != candidate.candidate_snapshot_hash
    assert candidate.candidate_snapshot_hash == delta.candidate_snapshot_hash


def test_confirmed_pending_transition_is_not_replaced_by_later_source(tmp_path) -> None:
    store = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=WorkspaceMutationGate())
    head = _head()
    candidate = _candidate(head, listings=("a", "b", "c"))
    delta = compute_observed_delta(head=head, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    store.publish_candidate(candidate)
    store.publish_delta(delta)
    store.publish_plan(plan)
    first = store.set_pending_transition(
        candidate=candidate,
        delta=delta,
        plan=plan,
        frozen_at=NOW,
    )
    assert store.clear_unconfirmed_pending_transition(base_head_hash="wrong-base") is False
    assert store.clear_unconfirmed_pending_transition(base_head_hash=head.head_hash) is True
    first = store.set_pending_transition(
        candidate=candidate,
        delta=delta,
        plan=plan,
        frozen_at=NOW,
    )
    mandate = confirm_update_plan(
        plan=plan,
        confirmed_at=NOW,
        confirmation_token="confirmed-frozen-transition",
    )
    store.publish_mandate(mandate)
    confirmed = store.set_pending_transition(
        candidate=candidate,
        delta=delta,
        plan=plan,
        mandate=mandate,
        frozen_at=NOW,
    )
    assert confirmed.pending_hash != first.pending_hash
    assert store.pending_transition() == confirmed
    assert store.clear_unconfirmed_pending_transition(base_head_hash=head.head_hash) is False

    later = _candidate(
        head,
        listings=("a", "b", "d"),
        source_revision=canonical_hash("later-source"),
    )
    later_delta = compute_observed_delta(head=head, candidate=later)
    later_plan = compile_update_plan(delta=later_delta, policy_hashes=(canonical_hash("policy"),))
    store.publish_candidate(later)
    store.publish_delta(later_delta)
    store.publish_plan(later_plan)
    assert (
        store.set_pending_transition(
            candidate=later,
            delta=later_delta,
            plan=later_plan,
            frozen_at=NOW,
        )
        == confirmed
    )
    service = object.__new__(PreResearchDeltaService)
    service.writer_lease = SimpleNamespace(held=True)
    service.heads = store
    service.resolve_verified_head = lambda: head
    frozen_candidate, frozen_delta, frozen_plan = service.assess(
        candidate_document={"content_hash": canonical_hash("newer-external-source")},
        target_market_session=date(2026, 8, 3),
        observed_at=NOW,
    )
    assert frozen_candidate == candidate
    assert frozen_delta == delta
    assert frozen_plan == plan
    store.clear_pending_transition(expected_pending_hash=confirmed.pending_hash)
    assert store.pending_transition() is None


def test_disposable_membership_revision_advances_complete_frozen_tree_and_replays_noop(
    tmp_path,
) -> None:
    """Control: Disposable membership revision advances complete frozen tree and replays noop."""
    store = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=WorkspaceMutationGate())
    base = _head(marker="base")
    base_candidate = _candidate(base)
    base_delta = compute_observed_delta(head=base, candidate=base_candidate)
    base_plan = compile_update_plan(delta=base_delta, policy_hashes=(canonical_hash("policy"),))
    base_staged = stage_qualified_delta(
        delta=base_delta,
        ordered_qualified_listing_ids=base.ordered_listing_ids,
        quarantines=(),
    )
    store.publish_candidate(base_candidate)
    store.publish_delta(base_delta)
    store.publish_plan(base_plan)
    store.publish_staged_delta(base_staged)
    store.advance_head(
        expected_base_head_hash=None,
        next_head=base,
        candidate_snapshot_hash=base_candidate.candidate_snapshot_hash,
        delta_hash=base_delta.delta_hash,
        staged_delta_hash=base_staged.staged_delta_hash,
        update_plan_hash=base_plan.update_plan_hash,
        mandate_hash=None,
        child_hashes=(base.research_foundation_hash,),
        storage_evidence=_storage(),
        published_at=NOW,
    )

    observations = (
        PreResearchListingObservation(
            listing_id="b",
            source_member=True,
            local_history_start=base.research_history_start,
            local_history_end=base.target_market_session,
        ),
        PreResearchListingObservation(
            listing_id="c",
            source_member=True,
            local_history_start=base.research_history_start,
            local_history_end=base.target_market_session,
        ),
    )
    candidate = _candidate(
        base,
        listings=("b", "c"),
        observations=observations,
        source_revision=canonical_hash("membership-revision"),
    )
    delta = compute_observed_delta(head=base, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    mandate = confirm_update_plan(
        plan=plan,
        confirmed_at=NOW,
        confirmation_token="confirmed-complete-membership-revision",
    )
    child_hashes = tuple(canonical_hash(("revision-child", index)) for index in range(7))
    staged = stage_qualified_delta(
        delta=delta,
        ordered_qualified_listing_ids=("b", "c"),
        quarantines=(),
        staged_child_hashes=child_hashes,
    )
    next_head = _head(listings=("b", "c"), marker="membership-revision", candidate=candidate)
    for value, publish in (
        (candidate, store.publish_candidate),
        (delta, store.publish_delta),
        (plan, store.publish_plan),
        (staged, store.publish_staged_delta),
        (mandate, store.publish_mandate),
    ):
        publish(value)
    marker = store.advance_head(
        expected_base_head_hash=base.head_hash,
        next_head=next_head,
        candidate_snapshot_hash=candidate.candidate_snapshot_hash,
        delta_hash=delta.delta_hash,
        staged_delta_hash=staged.staged_delta_hash,
        update_plan_hash=plan.update_plan_hash,
        mandate_hash=mandate.mandate_hash,
        child_hashes=child_hashes,
        storage_evidence=_storage(),
        published_at=NOW,
    )
    assert marker.base_head_hash == base.head_hash
    assert store.current_head() == next_head
    assert store.load_candidate(base_candidate.candidate_snapshot_hash) == base_candidate

    replay_candidate = _candidate(
        next_head,
        observations=observations,
        source_revision=candidate.source_revision,
    )
    replay_delta = compute_observed_delta(head=next_head, candidate=replay_candidate)
    replay_plan = compile_update_plan(delta=replay_delta, policy_hashes=(canonical_hash("policy"),))
    assert replay_delta.revision_disposition is PreResearchRevisionDisposition.NOOP
    assert replay_plan.operations == ()


def test_post_hydration_active_set_fact_can_downgrade_fixed_screening() -> None:
    head = _head()
    candidate = _candidate(head, listings=("a", "b", "short-history"))
    delta = compute_observed_delta(head=head, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    pending = SimpleNamespace(
        base_head_hash=head.head_hash,
        candidate_snapshot_hash=candidate.candidate_snapshot_hash,
    )

    class Heads:
        @staticmethod
        def pending_transition():
            return pending

        @staticmethod
        def load_candidate(_content_hash):
            return candidate

    class Store:
        qualified = ("a", "b")

        readiness = SimpleNamespace(
            load=lambda _market_profile_id: SimpleNamespace(active_manifest_id="active")
        )

        @classmethod
        def load_universe_manifest(cls, _manifest_id):
            return SimpleNamespace(
                listings=tuple(SimpleNamespace(listing_id=value) for value in cls.qualified)
            )

    service = object.__new__(PreResearchDeltaService)
    service.heads = Heads()
    service.market_data = Store()
    service.resolve_verified_head = lambda: head
    assert plan.require_fixed_factor_screening
    assert service.pending_qualified_active_set_changed() is False
    Store.qualified = ("a", "b", "eligible")
    assert service.pending_qualified_active_set_changed() is True


def test_restart_repairs_lifecycle_after_head_advanced_before_fulfillment(tmp_path) -> None:
    """Control: Restart repairs lifecycle after head advanced before fulfillment."""
    heads = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=WorkspaceMutationGate())
    base = _head(marker="crash-base")
    base_candidate = _candidate(base, policy_hashes=PRE_RESEARCH_DELTA_POLICY_HASHES)
    base_delta = compute_observed_delta(head=base, candidate=base_candidate)
    base_plan = compile_update_plan(
        delta=base_delta, policy_hashes=PRE_RESEARCH_DELTA_POLICY_HASHES
    )
    base_staged = stage_qualified_delta(
        delta=base_delta,
        ordered_qualified_listing_ids=base.ordered_listing_ids,
        quarantines=(),
    )
    for value, publish in (
        (base_candidate, heads.publish_candidate),
        (base_delta, heads.publish_delta),
        (base_plan, heads.publish_plan),
        (base_staged, heads.publish_staged_delta),
    ):
        publish(value)
    heads.advance_head(
        expected_base_head_hash=None,
        next_head=base,
        candidate_snapshot_hash=base_candidate.candidate_snapshot_hash,
        delta_hash=base_delta.delta_hash,
        staged_delta_hash=base_staged.staged_delta_hash,
        update_plan_hash=base_plan.update_plan_hash,
        mandate_hash=None,
        child_hashes=(base.research_foundation_hash,),
        storage_evidence=_storage(),
        published_at=NOW,
    )

    candidate = _candidate(
        base,
        listings=("a", "b", "c"),
        source_revision=canonical_hash("crash-source"),
        policy_hashes=PRE_RESEARCH_DELTA_POLICY_HASHES,
    )
    delta = compute_observed_delta(head=base, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=PRE_RESEARCH_DELTA_POLICY_HASHES)
    mandate = confirm_update_plan(
        plan=plan,
        confirmed_at=NOW,
        confirmation_token="confirmed-crash-window-revision",
    )
    next_head = _head(listings=("a", "b", "c"), marker="crash-next", candidate=candidate)
    child_hashes = (
        next_head.panel_snapshot_hash,
        next_head.factor_screening_result_hash,
        next_head.factor_candidate_slate_hash,
        next_head.research_desk_factor_input_hash,
        next_head.causal_execution_outcome_snapshot_hash,
        next_head.research_foundation_hash,
        next_head.research_foundation_marker_hash,
    )
    staged = stage_qualified_delta(
        delta=delta,
        ordered_qualified_listing_ids=next_head.ordered_listing_ids,
        quarantines=(),
        staged_child_hashes=child_hashes,
    )
    for value, publish in (
        (candidate, heads.publish_candidate),
        (delta, heads.publish_delta),
        (plan, heads.publish_plan),
        (staged, heads.publish_staged_delta),
        (mandate, heads.publish_mandate),
    ):
        publish(value)
    pending = heads.set_pending_transition(
        candidate=candidate,
        delta=delta,
        plan=plan,
        mandate=mandate,
        frozen_at=NOW,
    )

    class CrashOnceStore:
        def __init__(self) -> None:
            self.fulfill_calls = 0
            self.block_calls = 0
            self.requirement = SimpleNamespace(
                transition_id="transition-1",
                lifecycle="REQUIRED",
                panel_snapshot_hash=None,
                factor_result_hash=None,
                factor_slate_hash=None,
                execution_outcome_hash=None,
                foundation_hash=None,
                revision_marker_hash=None,
            )

        def start_feature_universe_rebuild(self, _transition_id, *, observed_at):
            del observed_at
            self.requirement.lifecycle = "RUNNING"
            return self.requirement

        def fulfill_feature_universe_rebuild(self, _transition_id, **values):
            self.fulfill_calls += 1
            if self.fulfill_calls == 1:
                raise RuntimeError("crash after HEAD activation")
            self.requirement.lifecycle = "FULFILLED"
            for name, value in values.items():
                if name != "observed_at":
                    setattr(self.requirement, name, value)
            return self.requirement

        def block_feature_universe_rebuild(self, *_args, **_kwargs):
            self.block_calls += 1

        def feature_universe_rebuild_requirement(self, _transition_id):
            return self.requirement

        def feature_universe_rebuild_for_manifest(self, _manifest_revision):
            return self.requirement

    store = CrashOnceStore()
    service = object.__new__(PreResearchDeltaService)
    service.writer_lease = SimpleNamespace(held=True)
    service.heads = heads
    service.market_data = store
    service.foundation_state = store
    with pytest.raises(RuntimeError, match="crash after HEAD activation"):
        service.activate_staged_revision(
            candidate=candidate,
            delta=delta,
            plan=plan,
            staged=staged,
            next_head=next_head,
            storage_evidence=_storage(),
            published_at=NOW,
            mandate=mandate,
            transition_id="transition-1",
        )
    assert heads.current_head() == next_head
    assert heads.pending_transition() == pending
    assert store.block_calls == 0

    marker = service.finalize_pending_transition(published_at=NOW)
    assert marker is not None
    assert marker.next_head_hash == next_head.head_hash
    assert store.requirement.lifecycle == "FULFILLED"
    assert heads.pending_transition() is None


def test_tampered_marker_child_fails_closed(tmp_path) -> None:
    store = PreResearchHeadStore(artifact_root=tmp_path, mutation_gate=WorkspaceMutationGate())
    head = _head()
    candidate = _candidate(head)
    delta = compute_observed_delta(head=head, candidate=candidate)
    plan = compile_update_plan(delta=delta, policy_hashes=(canonical_hash("policy"),))
    staged = stage_qualified_delta(
        delta=delta,
        ordered_qualified_listing_ids=head.ordered_listing_ids,
        quarantines=(),
    )
    store.publish_candidate(candidate)
    store.publish_delta(delta)
    store.publish_plan(plan)
    store.publish_staged_delta(staged)
    marker = store.advance_head(
        expected_base_head_hash=None,
        next_head=head,
        candidate_snapshot_hash=candidate.candidate_snapshot_hash,
        delta_hash=delta.delta_hash,
        staged_delta_hash=staged.staged_delta_hash,
        update_plan_hash=plan.update_plan_hash,
        mandate_hash=None,
        child_hashes=(),
        storage_evidence=_storage(),
        published_at=NOW,
    )
    marker_path = (
        tmp_path
        / "pre-research-revisions"
        / "markers"
        / f"{blake3_filename(marker.marker_hash)}.json"
    )
    marker_path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        store.current_head()


@pytest.mark.proves("workspace_runtime.adjusted_return_revision_writes_the_appended_deltas")
def test_one_days_deltas_chain_alike_in_any_ledger_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish and reopen ordered deltas across Dailies and a ledger reset."""

    import json

    from alphalattice.control.workspace_runtime import artifacts
    from alphalattice.control.workspace_runtime.artifacts import ArtifactResolver
    from alphalattice.foundation.market_data_ops.returns.semantic_revisions import (
        AdjustedReturnSemanticRevisionPublisher,
        build_adjusted_return_semantic_revision,
    )
    from alphalattice.foundation.market_data_ops.storage.duckdb import (
        ProviderAdjustedSeriesRevision,
    )

    def row(listing_id: str, session: date, receipt: str) -> ProviderAdjustedSeriesRevision:
        return ProviderAdjustedSeriesRevision(
            receipt_hash=receipt * 64,
            listing_id=listing_id,
            provider="replay",
            prior_series_hash=None,
            next_series_hash="0" * 64,
            scope_start=session,
            scope_end=session,
            full_history=False,
            changed_value_count=1,
            changed_return_sessions=(session,),
            session_set_changed=True,
            uniform_rescale=False,
            source_receipt_hash="1" * 64,
            observed_at=datetime(2026, 9, 11, 13, 15, tzinfo=UTC),
        )

    earlier = (row("z", date(2026, 9, 9), "a"), row("m", date(2026, 9, 9), "b"))
    # A revision published before the order was canonical keeps its order for its readers.
    published = build_adjusted_return_semantic_revision(earlier)
    published = published.model_copy(
        update={
            "deltas": tuple(reversed(published.deltas)),
            "chain_hash": canonical_hash(
                [value.semantic_hash for value in reversed(published.deltas)]
            ),
        }
    )
    day = (row("q", date(2026, 9, 10), "c"), row("b", date(2026, 9, 10), "d"))
    observed = build_adjusted_return_semantic_revision((*earlier, *day), published=published)
    again = build_adjusted_return_semantic_revision((*earlier, *day[::-1]), published=published)
    assert observed.chain_hash == again.chain_hash
    assert observed.deltas[: published.cursor] == published.deltas
    assert canonical_hash([value.semantic_hash for value in observed.deltas[:2]]) == (
        published.chain_hash
    )
    assert [value.listing_id for value in observed.deltas[2:]] == ["b", "q"]

    resolver = ArtifactResolver(tmp_path)
    base = resolver.publish_adjusted_return_semantic_revision(
        payload=published.model_dump(mode="json"), chain_hash=published.chain_hash
    )
    revisions = tmp_path / "data-operations" / "adjusted-return-semantic-revisions"
    before = revisions / f"{blake3_filename(published.chain_hash)}.json"
    original = before.read_bytes()
    ledger = (*earlier, *day)
    publisher = AdjustedReturnSemanticRevisionPublisher(
        store=SimpleNamespace(provider_adjusted_semantic_ledger=lambda: ledger),
        resolver=ArtifactResolver(tmp_path),
    )
    assert publisher.refresh() == observed
    after = revisions / f"{blake3_filename(observed.chain_hash)}.json"
    saved = json.loads(after.read_bytes())
    assert saved["deltas"] == observed.model_dump(mode="json")["deltas"][published.cursor :]
    assert before.read_bytes() == original

    ledger = (*earlier[::-1], *day, row("a", date(2026, 9, 11), "e"))
    latest = publisher.refresh()
    assert (
        publisher.load()
        == latest
        == build_adjusted_return_semantic_revision(ledger, published=observed)
    )
    assert latest.deltas[: observed.cursor] != observed.deltas
    path = revisions / f"{blake3_filename(latest.chain_hash)}.json"
    assert json.loads(path.read_bytes())["deltas"] == latest.model_dump(mode="json")["deltas"][:1]
    assert ArtifactResolver(tmp_path).load_adjusted_return_semantic_revision(base.uri) == (
        published.model_dump(mode="json")
    )
    opened: list[Path] = []
    read_part = artifacts.verified_bytes

    def count_part_read(part: Path) -> tuple[bytes, str]:
        opened.append(part)
        return read_part(part)

    with monkeypatch.context() as scope:
        scope.setattr(artifacts, "verified_bytes", count_part_read)
        assert publisher.refresh() == latest
    assert sorted(opened) == sorted((path, after, before))

    before.write_bytes(b"{}")
    with pytest.raises(ValueError, match=published.chain_hash):
        publisher.load()
    before.unlink()
    with pytest.raises(ValueError, match=published.chain_hash):
        publisher.load()
    before.write_bytes(original)

    ledger = (row("reset", date(2026, 9, 12), "f"),)
    reset = publisher.refresh()
    assert publisher.load() == reset
    path = revisions / f"{blake3_filename(reset.chain_hash)}.json"
    assert json.loads(path.read_bytes()) == reset.model_dump(mode="json")
    assert ArtifactResolver(tmp_path).load_adjusted_return_semantic_revision(base.uri) == (
        published.model_dump(mode="json")
    )


@pytest.mark.parametrize(
    "verified,member,tail,lookback,recorded_append",
    [
        (0, 0, 0, 0, False),
        (1, 1, 0, 0, False),
        (1, 0, 0, 0, False),
        (1, 1, 1, 0, False),
        (0, 1, 1, 0, False),
        (1, 1, 0, 1, False),
        pytest.param(0, 1, 1, 0, True, id="recorded-append-after-halt"),
    ],
)
def test_unconsumed_feature_source_change_set_rejects_unknown_session_change(
    verified: int, member: int, tail: int, lookback: int, recorded_append: bool
) -> None:
    """A set change is admitted only where a session outside the listing's history explains it."""
    from functools import partial

    from alphalattice.control.data_platform.maintenance.coordinator import (
        WorkspaceMaintenanceCoordinator,
    )
    from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
    from alphalattice.foundation.market_data_ops.storage.duckdb import (
        FeatureSourceDelta,
        ProviderAdjustedSeriesRevision,
    )
    from tests.workspace_maintenance.acquisition_manifest import NOW as AT
    from tests.workspace_maintenance.acquisition_manifest import (
        acquisition_manifest,
        stored_actions,
    )

    manifest, end, held = acquisition_manifest(), date(2026, 8, 3), date(2026, 7, 15)
    # A late dividend revises a held session; a tail or a never-member lookback day explains it.
    sessions = (
        (end,) if recorded_append else (*(date(2026, 7, 10),) * lookback, held, *(end,) * tail)
    )
    revision = ProviderAdjustedSeriesRevision(
        receipt_hash="1" * 64,
        listing_id="listing-aapl",
        provider="fixture",
        prior_series_hash="a" * 64,
        next_series_hash="b" * 64,
        scope_start=date(2026, 7, 1),
        scope_end=end,
        full_history=False,
        changed_value_count=1,
        changed_return_sessions=sessions,
        session_set_changed=True,
        uniform_rescale=False,
        source_receipt_hash="2" * 64,
        observed_at=AT,
        disclosed={"tail_append": True} if recorded_append else {},
    )
    # A prior maintenance pass wrote the Feature tail before publishing its Panel.
    pending_append = bool(tail and not recorded_append)
    appends = (FeatureSourceDelta("listing-aapl", (end,), "3" * 64),) if pending_append else ()
    store = SimpleNamespace(
        load_universe_manifest_revision=lambda _revision: manifest,
        feature_source_appends=lambda *_, **__: appends,
        raw_bar_semantic_deltas_since=lambda *_, **__: (),
        provider_adjusted_semantic_deltas_since=lambda *_, **__: (revision,),
        verified_feature_source_session_sets=lambda *_, **__: (
            frozenset({"listing-aapl"}) if verified else frozenset()
        ),
        # A member on the held day only: membership read day by day.
        membership_schedule=lambda *_, **__: SimpleNamespace(
            members=lambda day: ("listing-aapl" if member and day == held else "listing-msft",)
        ),
        current_sector_state=lambda _manifest: None,
        _connect=lambda *, read_only: stored_actions(
            "listing-aapl",
            manifest.profile.provider,
            held=(*sessions, end),
            learned=dict.fromkeys(sessions, AT),
        ),
    )
    coordinator = object.__new__(WorkspaceMaintenanceCoordinator)
    coordinator.market_data = coordinator.feature_state = store
    coordinator.manifest = manifest
    coordinator.feature_foundation = SimpleNamespace(
        catalog=FeatureCatalog.load(), panel=SimpleNamespace(policy_hash="legacy")
    )
    reconcile = partial(
        coordinator._unconsumed_feature_source_change_set,
        {
            "manifest_revision": manifest.revision_sha256,
            "sector_revision": "old-sector",
            "as_of_session": date(2026, 7, 31),
            "activated_at": AT - timedelta(hours=1),
        },
        through=end,
    )
    try:
        changes = reconcile()
    except ValueError as refused:
        result = refused.args
    else:
        (change,) = changes.listing_changes
        result = change.new_sessions, change.adjusted_return_change_sessions
    if recorded_append or (verified and (tail or lookback or not member)):
        assert result == ((end,) if pending_append else (), sessions)
    else:
        assert result == ("provider session-set change unexplained", "listing-aapl")
