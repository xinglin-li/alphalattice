"""A past decision on one listing carries forward only while its own facts still stand."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest

from alphalattice.capabilities.domain_contracts.identity import canonical_hash
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputGateway,
    FeatureInputPolicy,
    ListingQualityEvidence,
    QuarantineContinuation,
    QuarantineContinuationRefusal,
    RawRetentionDecisionProof,
    choices_still_waiting,
    matching_raw_retention_proof,
)
from tests.feature_input_gateway.gateway_support import (
    DAY_ONE,
    DAY_TWO,
    NOW,
    _anomaly_evidence,
    _evidence,
    _manifest,
    _panel_impact,
    _quarantine_decision,
    _sectors,
    _temporal,
)

TEST_SOURCE = "src/alphalattice/foundation/feature_engine/inputs/gateway.py"


def _ended_evidence(
    code: str = "data.maintenance_stale_payload", *, through: date = date(2026, 7, 31)
):
    """What the coordinator records for a listing whose source has no bar for the session."""
    return ListingQualityEvidence(
        listing_id="listing-000",
        provider="fixture",
        range_start=DAY_ONE[0][0],
        range_end=through,
        evidence_hash=canonical_hash([code, through]),
        failure_code=code,
        reason_codes=(code.upper().replace(".", "_"),),
        retry_exhausted=True,
    )


@pytest.mark.proves("feature_engine.a_set_aside_listing_without_bars_stays_set_aside")
@pytest.mark.parametrize("original", ["ended", "unexplained_move"])
@pytest.mark.parametrize(
    "code", ["data.maintenance_stale_payload", "data.empty_payload", "data.provider_fetch_failed"]
)
def test_a_set_aside_listing_whose_bars_have_not_come_back_stays_set_aside(original, code) -> None:
    """No second decision while its source has no bar; it is judged again once one comes."""
    gateway = FeatureInputGateway()
    first = _ended_evidence() if original == "ended" else _anomaly_evidence(closes=DAY_ONE)
    case, execution, standing = _quarantine_decision(
        gateway, first, option_id="recoverable_quarantine"
    )

    def judge(quarantine, current, day):
        return gateway.continue_quarantine(
            quarantine=quarantine,
            original_case=case,
            original_option_id="recoverable_quarantine",
            original_execution_policy_hash=gateway.policy.policy_hash,
            original_execution=execution,
            current=current,
            observed_at=NOW + timedelta(days=day),
        )

    second = judge(standing, _ended_evidence(code, through=date(2026, 8, 3)), 1)
    assert isinstance(second, QuarantineContinuation), second
    assert second.rule == "recoverable_quarantine.source_still_without_bars.v1"
    assert second.quarantine.execution_receipt_hash == standing.execution_receipt_hash
    document = json.dumps(second.document(), sort_keys=True)
    assert QuarantineContinuation.read_document(document) == second
    # Its source may stop answering in another way on the next day; the listing still waits.
    third = judge(second.quarantine, _ended_evidence(through=date(2026, 8, 4)), 2)
    assert isinstance(third, QuarantineContinuation)
    # Bars again: a clean history is admitted, never continued; the move first judged stands as
    # decided; and a history that fails otherwise is a new question.
    clean = _anomaly_evidence(closes=DAY_TWO, actions=frozenset({date(2026, 7, 31)}))
    assert "EVIDENCE_ADMITTED" in judge(third.quarantine, clean, 3).reasons
    moved = judge(third.quarantine, _anomaly_evidence(closes=DAY_TWO), 3)
    assert isinstance(moved, QuarantineContinuation) == (original == "unexplained_move")
    corrupted = _ended_evidence("data.sanitizer.corrupted_payload")
    assert isinstance(judge(standing, corrupted, 1), QuarantineContinuationRefusal)


@pytest.mark.proves("feature_engine.a_decision_on_a_refused_row_holds_for_that_row")
@pytest.mark.parametrize(
    ("code", "decided", "now", "reason"),
    [
        ("data.price_action_sentinel_quarantine", "row", "row", None),
        ("data.sentinel.bar_session_not_trading", "row", "row", None),
        ("data.price_action_sentinel_quarantine", "row", "corrected", "ANOMALY_CHANGED"),
        ("data.price_action_sentinel_quarantine", "row", None, "ANOMALY_CHANGED"),
        # decided by a release that named no row: asked once more
        ("data.price_action_sentinel_quarantine", None, "row", "ORIGINAL_ANOMALY_SIGNATURE_ABSENT"),
        # any other failure names no move and no row to compare
        ("data.adjusted_close_mismatch", "row", "row", "ORIGINAL_ANOMALY_SIGNATURE_ABSENT"),
    ],
)
def test_a_decision_holds_for_the_refused_row_it_was_made_on_alone(code, decided, now, reason):
    """The person set a listing aside for a row its refresh refused: the same row on the next day
    is no new question, and anything else is."""
    gateway = FeatureInputGateway()

    def evidence(row, day):
        signature = None if row is None else canonical_hash(row)
        return replace(_ended_evidence(code, through=day), anomaly_signature_hash=signature)

    case, execution, standing = _quarantine_decision(
        gateway, evidence(decided, date(2026, 7, 31)), option_id="recoverable_quarantine"
    )
    judged = gateway.continue_quarantine(
        quarantine=standing,
        original_case=case,
        original_option_id="recoverable_quarantine",
        original_execution_policy_hash=gateway.policy.policy_hash,
        original_execution=execution,
        current=evidence(now, date(2026, 8, 3)),
        observed_at=NOW + timedelta(days=1),
    )
    if reason is not None:
        assert isinstance(judged, QuarantineContinuationRefusal) and judged.reasons == (reason,)
        return
    assert isinstance(judged, QuarantineContinuation)
    assert judged.rule == "recoverable_quarantine.unchanged_refused_row.v1"
    document = json.dumps(judged.document(), sort_keys=True)
    assert QuarantineContinuation.read_document(document) == judged


def _raw_moves(gateway: FeatureInputGateway, manifest, failed: set[int], *, reseal: str = ""):
    """The cases `gateway` raises for unexplained raw moves; `reseal` changes the first's hash."""
    evidence = _evidence(
        manifest, failed=failed, failure_code="data.unexplained_raw_move", extreme=True
    )
    if reseal:
        evidence = (replace(evidence[0], evidence_hash=canonical_hash(reseal)), *evidence[1:])
    sectors = _sectors(manifest)
    return gateway.assess(
        candidate_manifest=manifest,
        evidence=evidence,
        sector_by_listing_id=sectors,
        temporal_boundary=_temporal(),
        observed_at=NOW,
        panel_impact=_panel_impact(manifest, sectors),
    ).agent_cases


@pytest.mark.proves("feature_engine.a_bad_price_is_set_aside_only_over_whole_sectors")
@pytest.mark.parametrize("sectors_whole", [True, False], ids=["members-alone", "with-a-candidate"])
def test_a_bad_price_can_be_set_aside_only_where_every_sector_is_known(sectors_whole: bool) -> None:
    """Setting a listing aside is judged on the panel it leaves, which needs every Sector: beside a
    candidate with none the case offers only a retry or a wait, so the candidate waits outside."""
    manifest = _manifest(40)
    failed = _evidence(manifest, failed={0}, failure_code="data.price_action_sentinel_quarantine")
    unknown = manifest.listings[-1].listing_id
    known = {
        listing: sector
        for listing, sector in _sectors(manifest).items()
        if sectors_whole or listing != unknown
    }
    (case,) = (
        FeatureInputGateway()
        .assess(
            candidate_manifest=manifest,
            evidence=failed,
            sector_by_listing_id=known,
            temporal_boundary=_temporal(),
            observed_at=NOW,
            panel_impact=_panel_impact(manifest, known) if sectors_whole else None,
            sector_unknown_listing_ids=frozenset(() if sectors_whole else (unknown,)),
        )
        .agent_cases
    )
    offered = {option.option_id for option in case.options}
    assert "wait_for_provider_recovery" in offered
    assert ("recoverable_quarantine" in offered) == sectors_whole


_NO_BAR, _OTHER = "data.maintenance_stale_payload", "data.provider_fetch_failed"


@pytest.mark.proves("feature_engine.a_failure_as_wide_as_the_source_is_the_sources")
@pytest.mark.parametrize(
    ("failed", "cohort"),
    [
        pytest.param(dict.fromkeys(range(50), _NO_BAR), 50, id="no-bars-for-anyone"),
        pytest.param(dict.fromkeys(range(25), _NO_BAR), 25, id="the-threshold"),
        pytest.param(dict.fromkeys(range(24), _NO_BAR), 0, id="one-below-it"),
        pytest.param(
            {one: _NO_BAR if one < 13 else _OTHER for one in range(25)}, 0, id="two-causes"
        ),
        pytest.param(dict.fromkeys(range(0, 50, 10), _NO_BAR), 5, id="one-whole-sector"),
        pytest.param(dict.fromkeys(range(0, 40, 10), _NO_BAR), 0, id="all-of-it-but-one"),
        pytest.param({3: _NO_BAR}, 0, id="one-listings-own"),
        pytest.param({}, 0, id="nobody-failed"),
    ],
)
def test_a_failure_is_the_sources_once_so_many_share_it(failed, cohort) -> None:
    """Fifty listings in ten sectors of five."""
    found = FeatureInputGateway().source_cohort(
        tuple(
            replace(_ended_evidence(code), listing_id=f"listing-{one:03d}")
            for one, code in failed.items()
        ),
        active_count=50,
        sector_by_listing_id={f"listing-{one:03d}": f"Sector {one % 10}" for one in range(50)},
    )
    assert (0 if found is None else len(found[2])) == cohort


@pytest.mark.proves("feature_engine.a_retention_choice_continues_only_its_own_case")
def test_a_retention_choice_continues_only_its_own_unchanged_case() -> None:
    """Changed evidence, scope, policy, membership or authority each ends a kept raw move."""
    gateway = FeatureInputGateway()
    manifest = replace(_manifest(40), membership_fingerprint=canonical_hash("membership"))
    each = _raw_moves(gateway, manifest, {0, 1, 10, 11, 20, 21})  # two in each of three sectors
    assert [(c.case_kind, len(c.listing_ids)) for c in each] == [("LISTING", 1)] * 6
    case, _ = _raw_moves(gateway, manifest, {0, 10})
    option = next(o for o in case.options if o.option_id == "retain_isolated_raw_move_with_caveat")
    proof = RawRetentionDecisionProof(
        case=case,
        receipt_hash=canonical_hash("receipt"),
        execution_receipt_hash=canonical_hash("execution"),
        execution_policy_hash=gateway.policy.policy_hash,
        actor_kind="HUMAN",
        actor_id="person",
        option_hash=option.option_hash,
        retained_evidence=tuple((e.listing_id, e.evidence_hash) for e in case.evidence),
        receipt_document="{}",
        effect_document="{}",
        market_profile_id=manifest.profile.market_profile_id,
        membership_fingerprint=manifest.membership_fingerprint,
        universe_membership_basis=manifest.universe_membership_basis,
        universe_policy_type=manifest.universe_policy_type,
        universe_components=manifest.universe_components,
        research_use_class=manifest.research_use_class,
        source_listing_ids=tuple(item.listing_id for item in manifest.listings),
    )

    def continued(case=case, manifest=manifest, proofs=(proof,), policy=gateway.policy):
        return matching_raw_retention_proof(
            case=case, candidate_manifest=manifest, proofs=proofs, policy_hash=policy.policy_hash
        )

    assert continued() is proof
    assert continued(proofs=(proof, proof)) is proof  # one receipt read twice is one choice
    assert continued(case=_raw_moves(gateway, manifest, {0, 10}, reseal="changed")[0]) is None
    (broader, *_) = _raw_moves(gateway, manifest, {0, 1, 2, 3, 10, 11, 12, 20, 21, 22})
    assert broader.case_kind == "AGGREGATED" and continued(case=broader) is None
    other = FeatureInputPolicy(provider_retry_delay_seconds=301)
    (stricter, _) = _raw_moves(FeatureInputGateway(other), manifest, {0, 10})
    assert continued(case=stricter, policy=other) is None
    foreign = replace(manifest, membership_fingerprint=canonical_hash("foreign"))
    assert continued(manifest=foreign) is None
    for changed in (
        {"actor_kind": "UNKNOWN"},
        {"actor_kind": "HOST_FALLBACK"},  # a rule's choice whose authority was not proved
        {"option_hash": canonical_hash("foreign option")},
    ):
        assert continued(proofs=(replace(proof, **changed),)) is None, changed
    second = replace(proof, receipt_hash=canonical_hash("second receipt"))
    assert continued(proofs=(proof, second)) is None  # two sealed choices: neither is taken


@pytest.mark.proves("feature_engine.a_choice_waits_only_while_its_prices_are_asked_of")
@pytest.mark.parametrize(
    ("asked", "saved", "waits"),
    [
        ([(0, "price")], {}, True),
        ([(0, "price"), (1, "other")], {}, True),
        ([(0, "another price")], {}, False),
        ([(1, "other")], {}, False),
        ([], {}, False),
        ([(0, "price")], {"option": "wait_for_provider_recovery"}, False),
        ([(0, "price")], {"actor": "HOST_FALLBACK"}, False),
        ([(0, "price")], {"effect": {"status": "quarantine_ready"}}, False),
        ([(0, "price")], None, False),
    ],
    ids=[
        "the-same-price",
        "beside-another-company",
        "another-row",
        "another-company-alone",
        "a-good-day",
        "a-wait-chosen",
        "the-hosts-own-rule",
        "already-in-effect",
        "no-choice-yet",
    ],
)
def test_a_choice_waits_only_while_the_day_asks_of_its_very_prices(asked, saved, waits) -> None:
    """An earlier day's choice to set a company aside stays open beside the day's own question on
    the same prices, and is closed by any other day, its effect, or another kind of choice."""
    manifest = _manifest(20)

    def cases(day: int, rows):
        evidence = [*_evidence(manifest)]
        for at, row in rows:
            failed = _evidence(
                manifest, failed={at}, failure_code="data.price_action_sentinel_quarantine"
            )[at]
            evidence[at] = replace(
                failed,
                evidence_hash=canonical_hash([at, row, day]),
                anomaly_signature_hash=canonical_hash(row),
            )
        return (
            FeatureInputGateway()
            .assess(
                candidate_manifest=manifest,
                evidence=tuple(evidence),
                sector_by_listing_id=_sectors(manifest),
                temporal_boundary=_temporal(),
                observed_at=NOW,
            )
            .agent_cases
        )

    [earlier] = cases(1, [(0, "price")])
    choice = None
    if saved is not None:
        option = saved.get("option", "recoverable_quarantine")
        actor = saved.get("actor", "HUMAN")
        receipt = {
            "submission": {"proposal": {"option_id": option}},
            "actor_submission": {"actor_kind": actor},
        }
        choice = {"receipt": receipt, "effect": saved.get("effect")}
    kept = choices_still_waiting([(earlier, choice)], cases(2, asked))
    assert kept == [earlier.case_token] * waits
