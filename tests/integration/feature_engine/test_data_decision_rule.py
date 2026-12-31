"""The Host's declared data-decision rule over the gateway's own cases (OP19)."""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from types import SimpleNamespace

import pytest

from alphalattice.control.data_platform.data_decision_rule import (
    FULL_HISTORY,
    DataDecisionRule,
    attach,
    audit,
    kept_listings,
)
from alphalattice.control.data_platform.maintenance.coordinator import (
    WorkspaceMaintenanceCoordinator,
)
from alphalattice.control.data_platform.maintenance.waiting_candidates import still_set_aside
from alphalattice.control.product_host.composition.research_workspace import (
    ResearchWorkspaceManifest,
)
from alphalattice.foundation.feature_engine.inputs.contracts import ListingQuarantine
from alphalattice.foundation.feature_engine.inputs.gateway import QuarantineContinuationRefusal
from alphalattice.foundation.market_data_ops.runtime.remediation import canonical_hash
from tests.feature_input_gateway.gateway_support import NOW


def test_a_rule_declared_before_the_precision_keeps_its_identity_decisions_and_stops() -> None:
    """requirement: upgrading keeps a rule's identity, so its manifest loads, its held
    decisions stay held; only a precision other than the shipped one is a new rule."""
    # The rule as the release before the precision recorded it: its fields, hashed.
    declared = {"max_cases": 3, "max_population_share": 0.02, "version": "data-decision-rule/1"}
    rule = DataDecisionRule(max_cases=3)
    assert rule.rule_hash == canonical_hash(declared)
    assert DataDecisionRule(max_cases=3, adjusted_precision=1e-5).rule_hash != rule.rule_hash
    assert rule.panel_agreement == (2e-6, 1e-12)
    assert DataDecisionRule(max_cases=3, panel_precision=1e-6).rule_hash != rule.rule_hash
    assert DataDecisionRule(max_cases=3, panel_floor=0.0).rule_hash != rule.rule_hash
    manifest = ResearchWorkspaceManifest.create(
        workspace_id="w",
        default_strategy_package_id=None,
        default_score_source_mode=None,
        strategy_artifacts=(),
        data_decision_rule=rule,
        strategy_installation="NOT_INSTALLED",
    )
    stored = manifest.model_dump(mode="json")
    assert stored["data_decision_rule"] == declared
    assert ResearchWorkspaceManifest.model_validate(stored) == manifest
    # An audit an earlier release left past its bound is recorded once the update has run it.
    stop = {
        "task_id": "t",
        "operation": FULL_HISTORY,
        "decided_by": "RULE",
        "status": "ESCALATED",
        "rule_hash": canonical_hash(declared),
        "listing_ids": ["A1", "A2", "A3"],
    }
    written: list[dict] = [stop]
    ran = {"A1": "A", "A2": "B", "A3": "C"}
    for _again in range(2):
        audit(rule, lambda: nullcontext({}), lambda: written, written.append, "t", ran)
        assert [(e["status"], e["listing_ids"]) for e in written[1:]] == [
            ("DECIDED_BY_RULE", ["A1", "A2", "A3"])
        ]
        written[-1]["task_id"] = "t"  # as its ledger writes it


def test_the_rule_keeps_stored_closes_only_while_its_goal_holds_and_records_each_keep() -> None:
    """requirement: the precision applies only under the rule's live authority, and every
    listing it kept is recorded on the goal that granted it; without that authority, none."""
    goal = {"goal_hash": "g" * 64}
    holding: list[object] = [goal]
    recorded: list[dict] = []

    def decide(*_: object) -> None:
        return None

    attach(
        decide,
        lambda *_: False,
        DataDecisionRule(),
        lambda: nullcontext(holding[0]),
        tuple,
        recorded.append,
        "t",
    )
    assert decide.precision() == 1e-6  # type: ignore[attr-defined]
    listing = type("Listing", (), {"listing_id": "L1", "symbol": "AAA"})()
    holding[0] = None  # the goal closes before the cycle records its change set
    parts = [["2026-07-27", "2026-07-29", 0.99], ["2026-07-30", "2026-07-31", 1.0]]
    split = {"ex_date": "2026-07-30", "first_session": "2026-07-27"}
    split |= {"last_session": "2026-07-29", "price_factor": 0.5, "volume_factor": 2.0}
    split |= {"receipt_hash": "h", "largest_difference": 0.0}
    changes = [{"listing_id": "L1", "adjusted_precision_kept": 5e-7, "adjustment_segments": parts}]
    decide.kept([changes[0] | {"raw_rebases": [split]}], [listing])  # type: ignore[attr-defined]
    assert [(r["listing_ids"], r["goal_hash"]) for r in recorded] == [(["L1"], "g" * 64)]
    entry = json.loads(json.dumps(recorded[0])) | {"rule_hash": "r"}  # as the Goal keeps it
    assert kept_listings([entry]) == {
        "L1": (
            "r",
            5e-7,
            tuple(map(tuple, parts)),
            (("2026-07-30", "2026-07-27", "2026-07-29", 0.5, 2.0, "h"),),
        )
    }
    plain = entry | {"raw_rebases": [[]], "largest_relative_differences": [4e-7]}  # a later keep
    assert kept_listings([entry, plain])["L1"][3] == kept_listings([entry])["L1"][3]
    assert decide.precision() == 0.0  # type: ignore[attr-defined]
    from alphalattice.control.data_platform.data_decision_rule import kept_observations

    rows = (type("Rebase", (), {"listing_id": "L1", "receipt_hash": "h", "kept_within": 3})(),)
    rows[0].kept_largest = 4e-7  # type: ignore[attr-defined]
    snapshot = type(
        "Snapshot", (), {"rebases": rows, "kept_blocks": (0, 2), "kept_agreement": None}
    )
    snapshot.snapshot_hash = "5" * 64  # type: ignore[attr-defined]
    decide.retained(snapshot)  # type: ignore[attr-defined]  # the goal closed: none recorded
    holding[0] = goal
    decide.retained(snapshot)  # type: ignore[attr-defined]
    assert kept_observations(json.loads(json.dumps(item)) for item in recorded) == (
        ("5" * 64, (("L1", "h", 3, 4e-7),), (0, 2), (1e-6, 1e-12)),
    )
    decide.panel_kept("L1", 3)  # type: ignore[attr-defined]
    entry = recorded[-1]
    assert entry["listing_id"] == "L1" and entry["kept_cells"] == 3
    assert entry["panel_agreement"] == [2e-6, 1e-12]
    assert entry["rule_hash"] == DataDecisionRule().rule_hash
    assert entry["goal_hash"] == goal["goal_hash"]
    holding[0] = None
    assert decide.panel_agreement() == (0.0, 0.0)  # type: ignore[attr-defined]
    decide.panel_kept("L1", 4)  # type: ignore[attr-defined]
    assert recorded[-1] == entry  # no keep is authorized after the Goal closes


@pytest.mark.proves("data_platform.another_price_row_is_another_question")
def test_another_refused_row_never_stands_under_the_decision_on_the_first() -> None:
    """A row that comes back corrected and is refused again, on a retry of the same request, is
    another evidence; and a company that waits has its refused row judged as a member's is: the
    decision on it goes on over the same row alone."""
    source = SimpleNamespace(provider=SimpleNamespace(name="provider"))
    request = SimpleNamespace(target_market_session=NOW.date(), request_hash="r")
    code, another = "data.price_action_sentinel_quarantine", canonical_hash("b")

    def evidence(document, of=code):
        return WorkspaceMaintenanceCoordinator.failed_listing_evidence(
            source, "one", of, request, document=document
        )

    rows = [evidence({"refused_rows": canonical_hash(name)}).evidence_hash for name in "aab"]
    assert rows[0] == rows[1] != rows[2]
    assert evidence({}).evidence_hash == evidence(None).evidence_hash
    assert evidence(None).evidence_hash == canonical_hash(["one", code, "r"])  # as it always was

    held = ListingQuarantine.create(
        listing_id="one",
        reason_codes=("PRICE",),
        evidence_hash=canonical_hash("evidence"),
        execution_receipt_hash=canonical_hash("the person's decision"),
        agent_proposal_hash=canonical_hash("proposal"),
        recheck_after_at=NOW + timedelta(days=1),
    )
    judged: list = []

    def judge(*, quarantine, current, **_):
        judged.append(current.anomaly_signature_hash)
        return QuarantineContinuationRefusal("one", quarantine.quarantine_hash, ("CHANGED",))

    coordinator = SimpleNamespace(
        market_data=SimpleNamespace(raw_bar_sessions_by_listing=lambda *_, **__: {"one": ()}),
        panel_state=SimpleNamespace(active_listing_quarantines=lambda *_, **__: (held,)),
        manifest=SimpleNamespace(
            revision_sha256="m", profile=SimpleNamespace(calendar_id="XNYS_XNAS")
        ),
        feature_input=SimpleNamespace(judge_standing_quarantine=judge),
        failed_listing_evidence=partial(
            WorkspaceMaintenanceCoordinator.failed_listing_evidence, source
        ),
    )

    def stays(failure_code):
        row = SimpleNamespace(failure_code=failure_code, change_document={"refused_rows": another})
        (kept,) = still_set_aside(coordinator, {"one": row}, request, NOW)
        return kept.execution_receipt_hash == held.execution_receipt_hash

    assert not stays(code) and judged == [another]
    assert stays("data.provider_schema_changed") and judged == [
        another
    ]  # it says nothing of a price
