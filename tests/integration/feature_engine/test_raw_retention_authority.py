"""A raw price move kept by a person or by the first use's rule, and when that choice holds."""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from pydantic import TypeAdapter

from alphalattice.control.data_platform.contracts import DataRemediationExecutionReceipt
from alphalattice.control.data_platform.maintenance.contracts import (
    MaintenanceTrigger,
    WorkspaceMaintenanceRequest,
)
from alphalattice.control.data_platform.maintenance.coordinator import (
    WorkspaceMaintenanceCoordinator,
)
from alphalattice.control.data_platform.remediation_case import (
    raw_retention_decision_proofs,
    seal_validated_data_remediation_execution,
)
from alphalattice.control.product_host.composition.application_session import (
    WorkspaceApplicationSession,
)
from alphalattice.control.product_host.data_preparation.remediation import (
    WorkspaceDataIssueApplication,
)
from alphalattice.foundation.feature_engine.catalog.contracts import FeatureCatalog
from alphalattice.foundation.feature_engine.contracts import canonical_hash
from alphalattice.foundation.feature_engine.inputs.gateway import (
    FeatureInputAgentCase,
    FeatureInputAssessment,
    FeatureInputGateway,
    FeatureInputGovernanceService,
    FeatureInputRemediationExecutor,
    matching_raw_retention_proof,
)
from alphalattice.foundation.feature_engine.storage.repositories import PanelStateRepository
from alphalattice.foundation.market_data_ops.sources.manifest import (
    build_quality_filtered_research_manifest,
)
from alphalattice.foundation.market_data_ops.storage.duckdb import MarketDataRepository
from alphalattice.protocols.actor_execution import ActorKind
from tests._support.identity_fixtures import fixture_digest
from tests.feature_input_gateway.gateway_support import (
    AS_OF,
    NOW,
    _evidence,
    _manifest,
    _panel_impact,
    _sectors,
    _temporal,
    mark_building,
    rule_goals,
    rule_retention_confirmations,
)
from tests.workspace_maintenance.registries import (
    carry_list_updates,
    read_kept_workspaces,
    registry_of,
)

MOVED = {0, 1}
"""Two listings of one sector: two separate cases, each with its own choice."""


def _facts(manifest, actor: str, *, minutes: int = 0) -> dict[str, object]:
    """What an assessment of `manifest` reads, its moved listings unexplained."""
    sectors = _sectors(manifest)
    return {
        "candidate_manifest": manifest,
        "evidence": _evidence(
            manifest,
            failed=MOVED,
            failure_code="data.unexplained_raw_move",
            extreme=True,
            unexplained_sessions=(NOW.date(),) if actor == "rule" else (),
        ),
        "sector_by_listing_id": sectors,
        "temporal_boundary": _temporal(),
        "panel_impact": _panel_impact(manifest, sectors),
        "observed_at": NOW + timedelta(minutes=minutes),
    }


def _without_last(manifest, dropped: int):
    """The manifest a quality filter derives by dropping its last, never moved, listings."""
    kept = tuple(item.listing_id for item in manifest.listings[:-dropped])
    return build_quality_filtered_research_manifest(manifest, eligible_listing_ids=kept)


@contextmanager
def _opened(root: Path, actor: str) -> Iterator[SimpleNamespace]:
    """A workspace's session and its data-issue owners, with the rule's authority for the rule."""
    rule_goals(root)  # one id for the folder, before anything is recorded under it
    with WorkspaceApplicationSession.acquire(root) as session:
        market = MarketDataRepository(session.workspace)
        panel = PanelStateRepository(market.database, market_data=market)
        goals = rule_goals(session.workspace) if actor == "rule" else None
        authority = goals.recorded_data_confirmation if goals else None
        yield SimpleNamespace(
            session=session,
            market=market,
            panel=panel,
            service=FeatureInputGovernanceService(
                market, panel, session.mutation_gate, FeatureInputGateway()
            ),
            application=WorkspaceDataIssueApplication(
                session, lambda: NOW, recorded_data_confirmation=authority
            ),
            goals=goals,
            authority=authority,
        )


def _retain(held: SimpleNamespace, case, confirm, *, minutes: int = 0) -> None:
    """Confirm and carry out the retention of one case's raw move."""
    option = next(o for o in case.options if o.option_id == "retain_isolated_raw_move_with_caveat")
    confirmation = confirm(
        case_token=case.case_token,
        evidence_hash=case.evidence_hash,
        option_id=option.option_id,
        option_hash=option.option_hash,
        caller="HUMAN",
    )
    effect = FeatureInputRemediationExecutor(held.service.gateway).execute(
        case=case,
        option=option,
        evidence_by_listing_id={item.listing_id: item for item in case.evidence},
        observed_at=NOW + timedelta(minutes=minutes),
        proposal_hash=confirmation["receipt_hash"],
        human_confirmed=True,
    )
    document = TypeAdapter(type(effect)).dump_python(effect, mode="json")
    held.panel.record_feature_input_effect(case.case_token, document)


def _build(root: Path, actor: str) -> SimpleNamespace:
    """The costly stage: a workspace whose two raw moves its actor kept, closed again."""
    manifest = _manifest(40, market_profile_id="us-current-index-research")
    manifest = replace(manifest, membership_fingerprint=canonical_hash("first-use-membership"))
    with _opened(root, "human") as held:
        facts = _facts(manifest, actor)
        cases = held.service.assess_and_record(**facts).agent_cases
        assert [(case.case_kind, len(case.listing_ids)) for case in cases] == [("LISTING", 1)] * 2
        mark_building(held.market, manifest, NOW)
        # What the list of pending decisions reads is what every page of the cases offers.
        offered, cursor = {}, None
        for _ in cases:
            page = held.application.readback(limit=1, cursor=cursor)
            offered |= {k: v for k, v in page["next_requests"].items() if k.startswith("preview:")}
            cursor = page["next_cursor"]
        assert cursor is None and len(offered) >= len(cases)
        batch = held.session.task_control_registry.record_collection()
        choices = held.application.offered_choices(batch)
        assert list(choices["next_requests"].items()) == list(offered.items())
        # With no reader of the books, every case is the person's, its company named.
        assert choices["on_holdings"].keys() == {case.case_token for case in cases}
        confirm = held.application.confirm
        if actor == "rule":
            confirm = rule_retention_confirmations(
                held.session, held.application, manifest, facts["evidence"], cases
            )
        for case in cases:
            _retain(held, case, confirm)
        tokens = {case.listing_ids: case.case_token for case in cases}
        built = SimpleNamespace(
            root=root,
            manifest=manifest,
            tokens=tokens,
            resolutions={k: held.panel.feature_input_resolution(t) for k, t in tokens.items()},
        )
    carry_list_updates(root, root)  # each copy is opened on a log of its own
    read_kept_workspaces()
    return built


@pytest.fixture(scope="module")
def stage(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], SimpleNamespace]:
    """Each actor's kept moves, built once for the module; `_copied` gives a case its own copy."""
    built: dict[str, SimpleNamespace] = {}

    def of(actor: str) -> SimpleNamespace:
        if actor not in built:
            built[actor] = _build(tmp_path_factory.mktemp(f"retained-{actor}") / "ws", actor)
        return built[actor]

    return of


@contextmanager
def _copied(stage: SimpleNamespace, root: Path, actor: str) -> Iterator[SimpleNamespace]:
    """The stage's workspace copied for one case and opened, with what the stage recorded."""
    shutil.copytree(stage.root, root)
    with _opened(root, actor) as held:
        held.manifest, held.tokens, held.resolutions = (
            stage.manifest,
            stage.tokens,
            stage.resolutions,
        )
        yield held


@pytest.mark.parametrize("actor", ["human", "rule"])
def test_raw_retention_choice_continues_only_for_the_same_case_on_a_derived_manifest(
    tmp_path: Path,
    stage: Callable[[str], SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    actor: str,
) -> None:
    """A kept raw move stays kept, under its first receipt, when the manifest is derived again."""
    with _copied(stage(actor), tmp_path / "workspace", actor) as held:
        child = _without_last(held.manifest, 1)
        facts = _facts(child, actor, minutes=1)
        pending = held.service.assess_and_record(**facts)
        mark_building(held.market, child, NOW + timedelta(minutes=1))
        proofs = raw_retention_decision_proofs(
            held.panel, held.market, historical_authority=held.authority
        )
        assert held.application.current_decisions_ready()
        readback = held.application.readback()
        receipts = {key: row["receipt"]["receipt_hash"] for key, row in held.resolutions.items()}
        assert {
            tuple(issue["case"]["listing_ids"]): [
                (prior["receipt"]["receipt_hash"], prior["continuation_receipt_hash"])
                for prior in issue["prior_decisions"]
            ]
            for issue in readback["issues"]
        } == {key: [(receipt, receipt)] for key, receipt in receipts.items()}
        assert all(
            issue["continued_decision"] and issue["status"] == "CONFIRMED_PENDING_REVALIDATION"
            for issue in readback["issues"]
        )
        assert not any(
            key.startswith(("preview:", "delegate:")) for key in readback["next_requests"]
        )
        batch = held.session.task_control_registry.record_collection()
        loads, load = [], held.market.load_universe_manifest_revision
        with monkeypatch.context() as counted:
            counted.setattr(
                held.application.market,
                "load_universe_manifest_revision",
                lambda revision: loads.append(revision) or load(revision),
            )
            for given in (None, child):  # a manifest its caller holds is not read again
                offered = held.application.offered_choices(batch, given)
                assert offered == {"next_requests": {}, "on_holdings": {}}, (
                    "a continued decision asks nothing again"
                )
        assert sorted(loads) == sorted(
            [child.revision_sha256, *2 * [held.manifest.revision_sha256]]
        ), "each manifest the cases and their earlier decisions name is read once"
        matched = {
            case.listing_ids: matching_raw_retention_proof(
                case=case,
                candidate_manifest=child,
                proofs=proofs,
                policy_hash=held.service.gateway.policy.policy_hash,
            )
            for case in pending.agent_cases
        }
        assert {key: proof.case.case_token for key, proof in matched.items()} == held.tokens

        continued = held.service.assess_and_record(**facts, raw_retention_proofs=proofs)
        assert continued.assessment is FeatureInputAssessment.ADMITTED
        assert sorted(receipt for _, receipt in continued.admission.caveat_receipts) == sorted(
            row["effect"]["execution_receipt_hash"] for row in held.resolutions.values()
        )
        assert not held.panel.has_unresolved_feature_input(child.revision_sha256)
        assert held.resolutions == {
            key: held.panel.feature_input_resolution(token) for key, token in held.tokens.items()
        }


@pytest.mark.proves("feature_engine.two_retention_receipts_continue_neither")
@pytest.mark.parametrize("actor", ["human", "rule"])
def test_two_receipts_for_one_listing_continue_neither(
    tmp_path: Path, stage: Callable[[str], SimpleNamespace], actor: str
) -> None:
    """A person's second sealed choice for a listing is read beside the first; neither holds."""
    with _copied(stage(actor), tmp_path / "workspace", actor) as held:
        second = _without_last(held.manifest, 2)
        cases = held.service.assess_and_record(**_facts(second, "human", minutes=2)).agent_cases
        mark_building(held.market, second, NOW + timedelta(minutes=2))
        person = WorkspaceDataIssueApplication(held.session, lambda: NOW)
        _retain(held, cases[0], person.confirm, minutes=2)
        proofs = raw_retention_decision_proofs(
            held.panel, held.market, historical_authority=held.authority
        )
        both = [proof for proof in proofs if proof.case.listing_ids == cases[0].listing_ids]
        first = {"human": "HUMAN", "rule": "HOST_FALLBACK"}[actor]
        assert sorted(proof.actor_kind for proof in both) == sorted([first, "HUMAN"])
        assert len({proof.receipt_hash for proof in both}) == 2
        child = _without_last(held.manifest, 1)
        asked = held.service.gateway.assess(**_facts(child, actor, minutes=1)).agent_cases[0]
        assert asked.listing_ids == cases[0].listing_ids

        def continued(retained):
            return matching_raw_retention_proof(
                case=asked,
                candidate_manifest=child,
                proofs=tuple(retained),
                policy_hash=held.service.gateway.policy.policy_hash,
            )

        kept = held.resolutions[asked.listing_ids]["receipt"]["receipt_hash"]
        (alone,) = [proof for proof in both if proof.receipt_hash == kept]
        assert continued([alone]) == alone
        assert continued(both) is None


@pytest.mark.proves("feature_engine.a_rules_retention_needs_its_own_goal")
def test_a_rules_retention_is_proved_only_by_the_goal_that_delegated_it(
    tmp_path: Path, stage: Callable[[str], SimpleNamespace], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the delegating goal's own timely record, no choice of the rule is proved."""
    with _copied(stage("rule"), tmp_path / "workspace", "rule") as held:
        store, authority = held.goals.store, held.authority
        head = held.goals.first_use()  # the goal the rule helper opened, under its Host id
        entries = store.attributed(head.goal_id)
        late = held.goals.delegation_ends(head).isoformat()

        def proved(name: str = "", value: object = None, authority=authority):
            with monkeypatch.context() as fault:
                if name:
                    fault.setattr(store, name, lambda _: value)
                return raw_retention_decision_proofs(
                    held.panel, held.market, historical_authority=authority
                )

        assert {proof.case.listing_ids for proof in proved()} == held.tokens.keys()
        assert proved(authority=None) == ()
        assert proved("head", head.model_copy(update={"goal_id": UUID(int=8)})) == ()
        assert proved("attributed", tuple({**e, "recorded_at": late} for e in entries)) == ()
        foreign = tuple({**e, "rule_hash": fixture_digest("foreign-rule")} for e in entries)
        assert proved("attributed", foreign) == ()
        original = DataRemediationExecutionReceipt.model_validate(
            next(iter(held.resolutions.values()))["receipt"]
        )
        assert not authority(
            seal_validated_data_remediation_execution(
                **original.model_dump(exclude={"kind", "actor_submission", "receipt_hash"}),
                actor_kind=ActorKind.HOST_FALLBACK,
                actor_id="host-rule:foreign",
            )
        )


class _RuledDays:
    """One workspace's failures governed day by day under an open Goal's data rule: the real case
    store, gateway, Goal ledger and governance step, over evidence each day states."""

    def __init__(self, session: Any, manifest: Any) -> None:
        self.manifest, market = manifest, MarketDataRepository(session.workspace)
        self.market, self.panel = market, PanelStateRepository(market.database, market_data=market)
        self.service = FeatureInputGovernanceService(
            market, self.panel, session.mutation_gate, FeatureInputGateway()
        )
        mark_building(market, manifest, NOW)
        rule_retention_confirmations(session, None, manifest, (), ())  # opens the Goal
        self.goals = rule_goals(session.workspace)
        self.session, self.impact = session, _panel_impact(manifest, _sectors(manifest))
        self.service.assess_and_record(  # the clean day before, whose write makes the case store
            candidate_manifest=manifest,
            evidence=_evidence(manifest),
            sector_by_listing_id=_sectors(manifest),
            temporal_boundary=_temporal(),
            panel_impact=self.impact,
            observed_at=NOW,
        )
        self.owner = WorkspaceMaintenanceCoordinator(
            market_data=market,
            panel_state=self.panel,
            manifest=manifest,
            feature_state=SimpleNamespace(),
            provider=SimpleNamespace(name="fixture"),
            mutation_gate=session.mutation_gate,
            readiness_gate=SimpleNamespace(),
            feature_foundation=SimpleNamespace(catalog=FeatureCatalog.load()),
            registry=registry_of(market.path),
            feature_input=self.service,
            diagnose=self.goals.data_rule(UUID(int=9)),
            recorded_data_confirmation=self.goals.recorded_data_confirmation,
        )
        self.owner._bind_derived_manifest_evidence = lambda *_args, **_kwargs: True
        self.owner._bind_manifest = lambda *_args, **_kwargs: None

    def assess(self, evidence: Any, sectors: Any, entrants: Any, at: Any) -> SimpleNamespace:
        impact = None if entrants else self.impact
        result = self.service.assess_and_record(
            candidate_manifest=self.manifest,
            evidence=evidence,
            sector_by_listing_id=sectors,
            temporal_boundary=_temporal(),
            panel_impact=impact,
            observed_at=at,
            sector_unknown_listing_ids=entrants or frozenset(),
            raw_retention_proofs=raw_retention_decision_proofs(
                self.panel, self.market, historical_authority=self.goals.recorded_data_confirmation
            ),
        )
        return SimpleNamespace(
            manifest=self.manifest,
            result=result,
            evidence=evidence,
            panel_impact=impact,
            sector_source=self.manifest if entrants else None,
        )

    def govern(self, evidence: Any, sectors: Any, entrants: Any, at: Any) -> Any:
        """The day's governance, as the maintenance cycle runs it."""
        self.owner._govern_quality = lambda *_, **__: self.assess(evidence, sectors, entrants, at)
        self.owner._failed_members = lambda _: {
            item.listing_id
            for item in evidence
            if item.failure_code not in (None, "data.unexplained_raw_move")
        }
        request = WorkspaceMaintenanceRequest.create(
            market_profile_id=self.manifest.profile.market_profile_id,
            target_market_session=AS_OF,
            knowledge_cutoff_at=None,
            requested_at=NOW,
            trigger=MaintenanceTrigger.USER_REQUEST,
            membership_revision=self.manifest.revision_sha256,
            data_policy_hash="d" * 64,
            feature_policy_hash=self.service.gateway.policy.policy_hash,
        )
        return self.owner._handle_governance_result(
            self.owner._govern_quality(),
            maintenance_id="day",
            request=request,
            observed_at=at,
            observed_workers=1,
        )

    def person_sets_aside(self, evidence: Any, sectors: Any, listing: str, at: Any) -> None:
        """The person answers one re-raised case themselves, before the rule comes to it."""
        cases = self.assess(evidence, sectors, None, at).result.agent_cases
        case = next(case for case in cases if case.listing_ids == (listing,))
        option = next(v for v in case.options if v.option_id == "recoverable_quarantine")
        answered = WorkspaceDataIssueApplication(self.session, lambda: at).confirm(
            case_token=case.case_token,
            evidence_hash=case.evidence_hash,
            option_id=option.option_id,
            option_hash=option.option_hash,
            caller="HUMAN",
        )
        assert answered["status"] == "CONFIRMED_PENDING_REVALIDATION"

    def waiting(self) -> tuple[str, ...]:
        """The stocks whose case still waits for the person."""
        cases = map(
            FeatureInputAgentCase.read_document,
            self.panel.feature_input_case_documents(self.manifest.revision_sha256),
        )
        return tuple(
            sorted(
                case.listing_ids[0]
                for case in cases
                if self.panel.feature_input_resolution(case.case_token) is None
            )
        )

    def entries(self, status: str) -> list[dict[str, Any]]:
        """The Goal's own record of what the rule did with a case."""
        (goal,) = self.goals.store.goal_ids()
        return [e for e in self.goals.store.attributed(goal) if e.get("status") == status]


SETTLED, FAILED = ("listing-000", "listing-010", "listing-020", "listing-030"), "listing-001"


@pytest.mark.proves("product_host.a_scheduled_day_settles_what_its_rule_knows")
@pytest.mark.parametrize(
    ("changed", "beside", "partial", "asked", "stop"),
    [
        pytest.param((), True, True, (FAILED,), "data.truth_review_required", id="day-two"),
        pytest.param((), False, True, (), None, id="only-settled"),
        pytest.param(
            ("moved",), False, True, SETTLED[:1], "data.truth_review_required", id="moved"
        ),
        pytest.param(("no",), False, True, SETTLED[:1], "data.truth_review_required", id="own-no"),
        pytest.param((), False, False, (), None, id="no-recheck"),
    ],
)
def test_a_day_with_partial_sector_evidence_asks_nothing_its_rule_settled(
    tmp_path: Path,
    changed: tuple[str, ...],
    beside: bool,
    partial: bool,
    asked: tuple[str, ...],
    stop: str | None,
) -> None:
    """A day that rechecks entrants governs its failures before their Sector is known. The rule
    then holds a case it settled on the same anomaly, and decides none: a value that moved, the
    person's own later choice and a new failure are theirs."""
    manifest = _manifest(40, market_profile_id="us-current-index-research")
    sectors = _sectors(manifest)
    entrants = frozenset(item.listing_id for item in manifest.listings[35:]) if partial else None
    known = {k: v for k, v in sectors.items() if k not in (entrants or ())}
    settled = SETTLED if beside else SETTLED[:2]
    signatures = {name: fixture_digest(name) for name in settled}

    def day(number: int, moves: dict[str, str], failed: str | None = None) -> tuple[Any, ...]:
        return tuple(
            replace(
                item,
                range_end=item.range_end + timedelta(days=number),
                evidence_hash=canonical_hash([item.listing_id, number]),
                anomaly_signature_hash=moves.get(item.listing_id),
                **(
                    {"failure_code": "data.action_audit_invalid", "retry_exhausted": True}
                    | {"reason_codes": ("DATA_ACTION_AUDIT_INVALID",)}
                    if item.listing_id == failed
                    else {}
                ),
            )
            for item in _evidence(
                manifest,
                failed={int(name[-3:]) for name in moves},
                failure_code="data.unexplained_raw_move",
                extreme=True,
                unexplained_sessions=(NOW.date(),),
            )
        )

    with WorkspaceApplicationSession.acquire(tmp_path / "workspace") as session:
        world = _RuledDays(session, manifest)
        assert world.govern(day(0, signatures), sectors, None, NOW) is None
        first = {
            entry["listing_ids"][0]: entry["case_token"]
            for entry in world.entries("DECIDED_BY_RULE")
        }
        assert set(first) == set(settled)
        later = NOW + timedelta(days=1)
        if "no" in changed:
            world.person_sets_aside(day(1, signatures), sectors, SETTLED[0], later)
            later += timedelta(days=1)
        if "moved" in changed:
            signatures = {**signatures, SETTLED[0]: fixture_digest("one close revised")}
        evidence = day(2, signatures, FAILED if beside else None)
        outcome = world.govern(evidence, known, entrants, later)
        assert (outcome and outcome[2]) == stop
        assert world.waiting() == asked
        held = {entry["listing_ids"][0]: entry for entry in world.entries("HELD_BY_RULE")}
        assert set(held) == set(settled) - set(asked)
        assert {entry["case_count"] for entry in held.values()} == {len(asked)}
        # Its first decision and that day, where a recheck holds it; an ordinary day as before.
        assert {name: entry.get("held_from") for name, entry in held.items()} == {
            name: {"case_token": first[name], "session": AS_OF.isoformat()} if partial else None
            for name in held
        }
        assert len(world.entries("DECIDED_BY_RULE")) == len(settled)
