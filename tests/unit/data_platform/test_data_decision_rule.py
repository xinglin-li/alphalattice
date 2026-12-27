"""The Host's declared data-decision rule on its own: its bounds, its choices and what it holds."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import TypeAdapter, create_model

from alphalattice.control.data_platform.data_decision_rule import (
    ESCALATE,
    FULL_HISTORY,
    QUARANTINE,
    RETAIN,
    DataDecisionRule,
    Held,
    choice_in_waiting,
    held_decisions,
    same_day,
)
from alphalattice.control.data_platform.maintenance.contracts import (
    MaintenanceTrigger,
    WorkspaceDataUpdatePlan,
    WorkspaceMaintenanceRequest,
)
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputAgentCase,
    FeatureInputGateway,
)
from alphalattice.foundation.market_data_ops.runtime.remediation import canonical_hash
from alphalattice.kernel.identity import blake3_hex
from alphalattice.protocols.actor_execution import ActorKind
from tests._support.identity_fixtures import fixture_digest
from tests.feature_input_gateway.gateway_support import (
    NOW,
    _evidence,
    _manifest,
    _panel_impact,
    _sectors,
    _temporal,
)

TEST_SOURCE = "src/alphalattice/control/data_platform/data_decision_rule.py"


@pytest.mark.proves("data_platform.a_decision_rule_bounds_cases_and_listing_share_apart")
def test_the_case_count_and_listing_share_have_independent_bounds() -> None:
    """Grouped cases count once while their distinct listings decide the population share."""
    rule = DataDecisionRule()
    assert not rule.capped(10, 1000, affected_listings=20)
    assert rule.capped(11, 1000, affected_listings=1)
    assert rule.capped(1, 100, affected_listings=3)
    assert not rule.capped(1, 100, affected_listings=2)


def _cases(manifest: Any, evidence: Any) -> Any:
    sectors = _sectors(manifest)
    return (
        FeatureInputGateway()
        .assess(
            candidate_manifest=manifest,
            evidence=evidence,
            sector_by_listing_id=sectors,
            temporal_boundary=_temporal(),
            observed_at=NOW,
            panel_impact=_panel_impact(manifest, sectors),
        )
        .agent_cases
    )


@pytest.mark.proves("data_platform.a_decision_rule_bounds_cases_and_listing_share_apart")
@pytest.mark.parametrize(
    ("code", "leaving", "chosen"),
    [
        pytest.param("data.maintenance_stale_payload", True, QUARANTINE, id="bought-out"),
        pytest.param("data.provider_fetch_failed", True, QUARANTINE, id="its-ticker-is-gone"),
        pytest.param("data.maintenance_stale_payload", False, ESCALATE, id="no-change-waits"),
        pytest.param("data.unexplained_raw_move", True, ESCALATE, id="another-fault"),
    ],
)
def test_a_company_bought_out_while_its_change_waits_is_set_aside_on_a_short_list(
    code: str, leaving: bool, chosen: str
) -> None:
    """One of thirty is past the rule's 2%, which every other fault keeps."""
    manifest = _manifest(30)
    evidence = _evidence(manifest, failed={0}, failure_code=code)
    (case,) = _cases(manifest, evidence)
    rule = DataDecisionRule()
    scope = rule.scope([case], 30, (), {}, case.listing_ids if leaving else ())
    assert scope["capped"] == (chosen == ESCALATE)
    assert rule.ruling(case, evidence, scope, {})[0] == chosen


@pytest.mark.proves("data_platform.a_decision_rule_holds_what_it_settled")
@pytest.mark.parametrize(
    ("failed", "code", "sessions", "chosen"),
    [
        ({0}, "data.unexplained_raw_move", 1, RETAIN),
        ({0}, "data.unexplained_raw_move", 2, QUARANTINE),
        ({0}, "data.provider_timeout", 0, QUARANTINE),
        ({0, 1, 2}, "data.unexplained_raw_move", 1, ESCALATE),
    ],
    ids=("isolated-move", "repeated-move", "provider-timeout", "past-cap"),
)
def test_the_rule_retains_an_isolated_move_quarantines_the_rest_and_escalates_past_its_cap(
    failed: set[int], code: str, sessions: int, chosen: str
) -> None:
    """Control: Data rules bind decisions, escalation caps and corrections to recorded
    evidence."""
    manifest = _manifest(100)
    moved = tuple(date(2026, 6, day) for day in range(1, sessions + 1))
    anomaly_signature = fixture_digest("isolated-move")
    evidence = tuple(
        replace(item, unexplained_sessions=moved, anomaly_signature_hash=anomaly_signature)
        if item.failure_code
        else item
        for item in _evidence(
            manifest, failed=failed, failure_code=code, extreme=code.endswith("raw_move")
        )
    )
    sectors, cases = _sectors(manifest), _cases(manifest, evidence)
    rule = DataDecisionRule()
    capped = rule.capped(len(cases), len(manifest.listings), affected_listings=len(failed))
    assert [ESCALATE if capped else rule.choose(case, evidence) for case in cases] == [
        chosen
    ] * len(failed)
    # An audit counts toward no bound: two run earlier never push these cases past theirs.
    audited = {
        "operation": FULL_HISTORY,
        "decided_by": "RULE",
        "status": "DECIDED_BY_RULE",
        "rule_hash": rule.rule_hash,
        "listing_ids": ["A1", "A2"],
    }
    assert rule.scope(cases, len(manifest.listings), [audited])["capped"] == capped
    # Re-raised, each case this rule already decided on the same anomaly holds that decision
    # and counts toward no bound, however many there are.
    decided = {
        (item.listing_id, item.anomaly_signature_hash): rule.choose(case, evidence)
        for case in cases
        for item in case.evidence
        if item.listing_id in case.listing_ids
    }
    held = rule.scope(cases, len(manifest.listings), (), decided)
    assert held["case_count"] == 0 and not held["capped"]
    assert [rule.ruling(case, evidence, held, decided) for case in cases] == [
        (rule.choose(case, evidence), "HELD_BY_RULE") for case in cases
    ]
    if chosen != RETAIN:
        return
    # A provider correction since: the rule would quarantine now, so the held retain gives way
    # to a new decision that counts toward the bound and reads as changed.
    case = cases[0]
    corrected = replace(
        case,
        evidence=tuple(replace(item, provider_correction_observed=True) for item in case.evidence),
    )
    fresh = rule.scope((corrected,), len(manifest.listings), (), decided)
    assert fresh["case_count"] == 1
    assert rule.ruling(corrected, corrected.evidence, fresh, decided) == (
        QUARANTINE,
        "CHANGED_BY_RULE",
    )
    # The newest decision on an anomaly wins: the person's later choice ends the rule's hold,
    # and a quarantine since released holds nothing.
    document, key = json.dumps(case.document()), (case.listing_ids[0], anomaly_signature)

    def receipt(option: str, kind: str, actor: str) -> dict:
        proposal = {
            "option_id": option,
            "rationale": f"workspace-rule-goal:g; rule:{rule.rule_hash}",
        }
        return {
            "receipt": {
                "actor_submission": {"actor_kind": kind, "actor_id": actor},
                "submission": {"proposal": proposal},
            },
            "effect": {"status": "APPLIED"},
        }

    rule_actor = f"host-rule:{blake3_hex(rule.rule_hash)[:16]}"
    ruled = receipt(RETAIN, "HOST_FALLBACK", rule_actor)
    person = receipt(QUARANTINE, "HUMAN", "person")
    first = Held(RETAIN, case.case_token, case.evidence[0].range_end.isoformat())
    assert held_decisions([(document, ruled)], rule.rule_hash) == {key: first}
    # Held again on a later day, it is still that first decision and its day.
    next_day = tuple(
        replace(item, range_end=NOW.date(), evidence_hash=canonical_hash([item.listing_id, 1]))
        for item in evidence
    )
    (later,) = (
        FeatureInputGateway()
        .assess(
            candidate_manifest=manifest,
            evidence=next_day,
            sector_by_listing_id=sectors,
            temporal_boundary=_temporal(),
            observed_at=NOW,
            panel_impact=_panel_impact(manifest, sectors),
        )
        .agent_cases
    )
    assert later.case_token != case.case_token
    again = [(document, ruled), (json.dumps(later.document()), ruled)]
    assert held_decisions(again, rule.rule_hash) == {key: first}
    assert held_decisions([(document, ruled), (document, person)], rule.rule_hash) == {}
    set_aside = receipt(QUARANTINE, "HOST_FALLBACK", rule_actor)
    assert held_decisions([(document, set_aside)], rule.rule_hash) == {}
    assert held_decisions([(document, set_aside)], rule.rule_hash, {key[0]}) == {
        key: replace(first, option=QUARANTINE)
    }
    signed = rule.submission(cases[0], chosen, "goal-1")
    assert signed.actor_kind is ActorKind.HOST_FALLBACK
    assert signed.actor_id == rule_actor
    assert signed.submission.proposal.rationale == f"first-use-goal:goal-1; rule:{rule.rule_hash}"
    # The cap is the rule's identity: a changed number is another rule, with its own hash.
    assert DataDecisionRule(max_cases=3).rule_hash != rule.rule_hash


_Day: Any = create_model(
    "_Day",
    book=(str, ...),
    target=(date, ...),
    checkpoint_hash=(str, ...),
    data_plan=(WorkspaceDataUpdatePlan, ...),
)
"""A dated update's plan, by the fields its own second plan is compared by."""


def _sealed_day(revision: str, day: int = 10, policy: str = "p", book: str = "b") -> Any:
    """A day's plan, by the fields its own second plan is compared by."""
    target = date(2026, 9, day)
    request = WorkspaceMaintenanceRequest.create(
        market_profile_id="us",
        target_market_session=target,
        knowledge_cutoff_at=None,
        trigger=MaintenanceTrigger.USER_REQUEST,
        membership_revision=revision,
        data_policy_hash=fixture_digest(policy),
        feature_policy_hash=fixture_digest("features"),
        requested_at=datetime(2026, 9, 10, 22, len(revision), tzinfo=UTC),
    )
    before: Any = SimpleNamespace(manifest_revision=revision)
    data_plan = WorkspaceDataUpdatePlan.model_construct(before=before, request=request)
    return _Day.model_construct(
        book=book, target=target, checkpoint_hash=revision, data_plan=data_plan
    )


@pytest.mark.proves("data_platform.a_second_plan_is_the_days_own_but_for_its_rules_stock")
@pytest.mark.parametrize(
    ("again", "own"),
    [
        pytest.param(_sealed_day("AC"), True, id="without-the-stock-set-aside"),
        pytest.param(_sealed_day("A"), False, id="without-another-too"),
        pytest.param(_sealed_day("ABC"), False, id="with-every-stock-still"),
        pytest.param(_sealed_day("ACD"), False, id="with-one-that-joined"),
        pytest.param(_sealed_day("AC", 11), False, id="another-day"),
        pytest.param(_sealed_day("AC", policy="another"), False, id="another-data-policy"),
        pytest.param(_sealed_day("AC", book="another"), False, id="another-book"),
    ],
)
def test_a_second_plan_is_the_days_own_only_without_the_stock_its_rule_set_aside(
    again: Any, own: bool
) -> None:
    """Each universe here is named by its members, a letter each; the rule set B aside."""
    assert (
        same_day(_sealed_day("ABC"), again, lambda plan: plan.before.manifest_revision, {"B"})
        is own
    )


def _document(case: FeatureInputAgentCase) -> str:
    """The case as its store keeps it."""
    return TypeAdapter(FeatureInputAgentCase).dump_json(case).decode()


@pytest.mark.proves("data_platform.a_choice_not_yet_in_effect_waits_for_its_prices")
def test_a_choice_no_day_has_put_into_effect_waits_for_the_same_prices_alone() -> None:
    """The next day's case on the same prices finds the person's choice that had no effect yet. Any
    other row, company, list, option or policy, a closed case and the rule's own are asked."""
    gateway = FeatureInputGateway()

    def case(row: str, day: int, at: int = 0, of: str = "list") -> FeatureInputAgentCase:
        manifest = replace(_manifest(20), revision_sha256=canonical_hash(of))
        failed = replace(
            _evidence(manifest, failed={at}, failure_code="data.price_action_sentinel_quarantine")[
                at
            ],
            evidence_hash=canonical_hash([row, day]),
            anomaly_signature_hash=canonical_hash(row),
        )
        evidence = [*_evidence(manifest)]
        evidence[at] = failed
        (one,) = gateway.assess(
            candidate_manifest=manifest,
            evidence=tuple(evidence),
            sector_by_listing_id=_sectors(manifest),
            temporal_boundary=_temporal(),
            observed_at=NOW,
        ).agent_cases
        return one

    def saved(option: str = QUARANTINE, kind: str = "HUMAN", policy: str = "p", **more: object):
        return {
            "receipt": {
                "submission": {"proposal": {"option_id": option}},
                "actor_submission": {"actor_kind": kind},
                "execution_policy_hash": policy,
            },
            **more,
        }

    first, today = case("row", 1), case("row", 2)
    document = _document(first)

    def chosen(choices: list, asked: FeatureInputAgentCase, still_open: bool = True):
        own = (
            {document} if still_open and asked.manifest_revision == first.manifest_revision else ()
        )
        return choice_in_waiting(choices, asked, "p", waiting=own)

    def waits(choice: dict, asked: FeatureInputAgentCase = today, **more: bool) -> bool:
        return chosen([(document, choice)], asked, **more) is not None

    assert first.case_token != today.case_token
    assert chosen([(document, saved())], today) == (first, saved())
    assert not waits(saved(), still_open=False)
    assert not waits(saved(), case("row", 2, of="another list"))
    assert not waits(saved(), case("another row", 2)) and not waits(saved(), case("row", 2, at=1))
    assert not waits(saved(effect={"status": "quarantine_ready"}))
    assert not waits(saved(kind="HOST_FALLBACK")) and not waits(saved(policy="older"))
    assert not waits(saved(option="wait_for_provider_recovery"))
    later = _document(case("row", 3))
    executed = (later, saved(effect={"status": "quarantine_ready"}))
    assert chosen([(document, saved()), executed], today) is None
