"""Declared data choices and submissions, independent of local grant mechanics."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from functools import partial
from typing import Any, Literal, cast

from pydantic import ConfigDict, Field, TypeAdapter
from pydantic.dataclasses import dataclass

from alphalattice.control.data_platform.contracts import (
    DataRemediationActorSubmission,
    DataRemediationExecutionSubmission,
)
from alphalattice.foundation.feature_engine.inputs.gateway import (
    WITHOUT_BARS_CODES,
    FeatureInputAgentCase,
    ListingQualityEvidence,
    sets_aside_by_choice,
)
from alphalattice.foundation.market_data_ops.runtime.remediation import canonical_hash
from alphalattice.foundation.market_data_ops.sources.contracts import DataRemediationProposal
from alphalattice.foundation.market_data_ops.storage.action_audit import ADJUSTMENT_SEGMENTS
from alphalattice.foundation.market_data_ops.storage.rebase import RAW_REBASES
from alphalattice.kernel.identity import blake3_hex, is_blake3
from alphalattice.protocols.actor_execution.contracts import ActorKind

Authority = Callable[[], AbstractContextManager[Mapping[str, str] | None]]
"""What a Task's rule decides under: entered, it yields the revision that holds now, by its name
in the ledger, or None once it has ended. A decision is recorded inside, so nothing that ends
the authority returns while one is still being written under it."""

SHIPPED_PRECISION = 1e-6
"""The shipped `adjusted_precision`, outside a rule's identity: the release before it had none."""
SHIPPED_REBASE_PRECISION = 1e-6
"""The shipped `rebase_precision`, outside a rule's identity as `adjusted_precision` is: a kept
Feature reproduces within it, and a provider's whole-share rounding of a rescaled volume moves a
dollar volume by a few parts in 10^7."""
SHIPPED_REBASE_FLOOR = 1e-12
"""The shipped `rebase_floor`, outside a rule's identity as `adjusted_precision` is."""
SHIPPED_PANEL_PRECISION, SHIPPED_PANEL_FLOOR = 2e-6, 1e-12
"""Agreement after the Panel's cross-section preprocessing; defaults preserve old rule hashes."""


@dataclass(frozen=True, config=ConfigDict(extra="forbid"))
class DataDecisionRule:
    """The Host's declared workspace rule for data issues, never its results.

    An isolated verified move (one listing, one unexplained session, identity verified, no
    provider correction, retries spent) is retained with its caveat; any other case is
    quarantined, recoverably. Past the cap the rule decides none: many unexplained moves at
    once may be a source problem, a judgment it leaves to the agent. A changed rule is a new
    `rule_hash`, which every receipt it signs carries.

    Data cases (a move retained or quarantined) count against `max_cases` and the share of names
    they touch. A listing whose source changed its stored history counts toward no bound: the
    update reads its whole history itself, and the rule only records it.
    A re-raised case whose anomaly signature already carries this rule's decision holds it and
    counts toward no bound: the same evidence gets the same decision, not a new one.

    `adjusted_precision` is the relative difference within which a provider's re-sent adjusted
    close for a stored session leaves the stored value standing (raw closes unchanged): a
    later observation does not rewrite a published session. Past it the series restates.
    `rebase_precision` and `rebase_floor` are how closely a split's rebased listing's
    recomputed scale-free values (relative, and absolute near zero) must agree with those
    stored for its kept rows and frozen blocks to stay as stored.
    """

    max_cases: int = Field(default=10, ge=0, strict=True)
    max_population_share: float = Field(default=0.02, ge=0, le=1, allow_inf_nan=False, strict=True)
    adjusted_precision: float = Field(
        default=SHIPPED_PRECISION,
        ge=0,
        le=1e-3,
        allow_inf_nan=False,
        strict=True,
        exclude_if=lambda value: value == SHIPPED_PRECISION,
    )
    rebase_precision: float = Field(
        default=SHIPPED_REBASE_PRECISION,
        ge=0,
        le=1e-6,
        allow_inf_nan=False,
        strict=True,
        exclude_if=lambda value: value == SHIPPED_REBASE_PRECISION,
    )
    rebase_floor: float = Field(
        default=SHIPPED_REBASE_FLOOR,
        ge=0,
        le=1e-9,
        allow_inf_nan=False,
        strict=True,
        exclude_if=lambda value: value == SHIPPED_REBASE_FLOOR,
    )
    version: Literal["data-decision-rule/1"] = "data-decision-rule/1"
    panel_precision: float = Field(
        default=SHIPPED_PANEL_PRECISION, ge=0, le=2e-6, strict=True, allow_inf_nan=False,
        exclude_if=lambda value: value == SHIPPED_PANEL_PRECISION,
    )  # fmt: skip
    panel_floor: float = Field(
        default=SHIPPED_PANEL_FLOOR, ge=0, le=1e-9, strict=True, allow_inf_nan=False,
        exclude_if=lambda value: value == SHIPPED_PANEL_FLOOR,
    )  # fmt: skip

    @property
    def panel_agreement(self) -> tuple[float, float]:
        """The relative and absolute bound on kept Panel cells after a rebase."""
        return self.panel_precision, self.panel_floor

    @property
    def rebase_agreement(self) -> tuple[float, float]:
        """The relative and absolute agreement that keeps a rebased listing's rows as stored."""
        return self.rebase_precision, self.rebase_floor

    @property
    def rule_hash(self) -> str:
        """The rule's identity: its declared fields but a shipped precision (old rules keep it)."""
        return str(canonical_hash(_DECLARED.dump_python(self, mode="json")))

    def capped(self, cases: int, population: int, *, affected_listings: int) -> bool:
        """Count cases and distinct affected listings against the declared bounds."""
        return cases > self.max_cases or affected_listings > self.max_population_share * population

    @staticmethod
    def taken(
        case: FeatureInputAgentCase, decided: Mapping[tuple[str, str | None], str]
    ) -> str | None:
        """The option this rule last took for every listing's same anomaly, if one."""
        taken = {
            decided.get((item.listing_id, item.anomaly_signature_hash))
            for item in case.evidence
            if item.listing_id in case.listing_ids
        }
        return taken.pop() if len(taken) == 1 else None

    def held(
        self, case: FeatureInputAgentCase, decided: Mapping[tuple[str, str | None], str]
    ) -> str | None:
        """The option this rule took for the same anomaly, while still its fresh choice.

        The rule's choice on this case's own evidence must equal it: a provider correction, say,
        makes a new decision.
        """
        option = self.taken(case, decided)
        return option if option is not None and option == self.choose(case, case.evidence) else None

    def scope(
        self,
        cases: Sequence[FeatureInputAgentCase],
        population: int,
        records: Iterable[Mapping[str, Any]] = (),
        decided: Mapping[tuple[str, str | None], str] | None = None,
        leaving: Collection[str] = (),
    ) -> dict[str, Any]:
        """An escalated set keeps its original bound after partial choices or exclusion.

        A case this rule already decided on the same anomaly holds and counts toward no bound;
        the Task's audits keep their own. Nor does one of a company its index has dropped whose
        source has no bar of it any more (`leaving`): it was bought out while its change waits,
        which is no fault of the data, and is set aside however few companies the list has.
        """
        gone = {
            case.case_token
            for case in cases
            if case.failure_code in WITHOUT_BARS_CODES and set(leaving).issuperset(case.listing_ids)
        }
        held = gone | {case.case_token for case in cases if decided and self.held(case, decided)}
        prior = next(
            (
                row
                for row in records
                if row.get("rule_hash") == self.rule_hash
                and row.get("operation") != FULL_HISTORY
                and row.get("escalation_reason") == "RULE_BOUND_EXCEEDED"
            ),
            None,
        )
        counted = [case for case in cases if case.case_token not in held]
        counts = (
            {
                key: prior[key]
                for key in ("case_count", "affected_listing_count", "population_count")
            }
            if prior
            else {
                "case_count": len(counted),
                "affected_listing_count": len(
                    {listing for case in counted for listing in case.listing_ids}
                ),
                "population_count": population,
            }
        )
        return {
            **counts,
            "case_tokens": frozenset(case.case_token for case in cases),
            "gone": frozenset(gone),
            "capped": bool(prior)
            or self.capped(
                counts["case_count"],
                counts["population_count"],
                affected_listings=counts["affected_listing_count"],
            ),
        }

    def decide(
        self,
        case: FeatureInputAgentCase,
        evidence: tuple[ListingQualityEvidence, ...],
        scope: Mapping[str, Any],
    ) -> str:
        """Only a current case inside the original declared bound may be decided by rule, or one
        of a company that left its index and trades no more."""
        capped = scope["capped"] and case.case_token not in scope["gone"]
        return (
            ESCALATE
            if capped or case.case_token not in scope["case_tokens"]
            else self.choose(case, evidence)
        )

    def ruling(
        self,
        case: FeatureInputAgentCase,
        evidence: tuple[ListingQualityEvidence, ...],
        scope: Mapping[str, Any],
        decided: Mapping[tuple[str, str | None], str],
    ) -> tuple[str, str]:
        """This case's option and status: held, decided, changed, or escalated.

        A case holds this rule's decision when its anomaly carries it and the rule would decide
        the same now; a different fresh choice is a new decision, disclosed as changed.
        """
        held = self.held(case, decided) if case.case_token in scope["case_tokens"] else None
        option = held or self.decide(case, evidence, scope)
        before = self.taken(case, decided)
        status = (
            "HELD_BY_RULE"
            if held
            else "ESCALATED"
            if option == ESCALATE
            else "CHANGED_BY_RULE"
            if before is not None
            else "DECIDED_BY_RULE"
        )
        return option, status

    def choose(
        self, case: FeatureInputAgentCase, evidence: tuple[ListingQualityEvidence, ...]
    ) -> str:
        """The offered option this rule takes for `case`, over every listing's evidence."""
        own = [item for item in evidence if item.listing_id in case.listing_ids]
        isolated = (
            case.case_kind == "LISTING"
            and case.failure_code == "data.unexplained_raw_move"
            and len(own) == 1
            and all(
                item.reason_codes == ("UNEXPLAINED_RAW_MOVE",)
                and item.identity_verified
                and not item.provider_correction_observed
                and item.retry_exhausted
                and len(item.unexplained_sessions) == 1
                for item in own
            )
        )
        offered = {option.option_id for option in case.options}
        preferred = (RETAIN,) * isolated + (QUARANTINE, ESCALATE)
        return next((option for option in preferred if option in offered), ESCALATE)

    def submission(
        self,
        case: FeatureInputAgentCase,
        option_id: str,
        goal_id: str,
        *,
        authority: str = "first-use-goal",
    ) -> DataRemediationActorSubmission:
        """The Host's signed choice: HOST_FALLBACK, the goal's delegation and this rule."""
        proposal = DataRemediationProposal(
            run_id=case.run_id,
            case_token=case.case_token,
            evidence_hash=case.evidence_hash,
            option_id=option_id,
            rationale=f"{authority}:{goal_id}; rule:{self.rule_hash}",
        )
        payload = {
            "kind": "DataRemediationExecutionSubmission",
            "proposal": proposal.model_dump(mode="json"),
        }
        return DataRemediationActorSubmission(
            submission=DataRemediationExecutionSubmission(
                **payload, submission_hash=canonical_hash(payload)
            ),
            actor_kind=ActorKind.HOST_FALLBACK,
            actor_id=rule_actor_id(self.rule_hash),
        )


RETAIN = "retain_isolated_raw_move_with_caveat"
QUARANTINE = "recoverable_quarantine"
ESCALATE = "escalate_data_truth_conflict"
RULED_RUNS = {
    "portfolio_public_watermark_advancement": "RESEARCH_UPDATE_RUN",
    "workspace_data_update": "DATA_UPDATE_RUN",
}
"""The Task kinds the workspace rule decides, whoever ran them: a dated book's update and a data
update, so the same evidence gets the same decision."""
RULE_TASK = "workspace-rule-task"
"""The authority of the rule's choices for a Task no open Goal owns, kept under that Task."""
RULED_TASKS = frozenset({*RULED_RUNS, "workspace_preparation"})
"""The Task kinds the rule decides for with no Goal: an update's, and a person's own preparation."""
AGENT_CHOICE = "data-choice-goal"
"""The authority of an agent's own choice, under its open Goal, on a case the rule left it whose
companies no book holds; a choice on a held company is the person's."""


_DECLARED = TypeAdapter(DataDecisionRule)

AUDIT = "full_history_audit"
"""A full-history audit an update ran under the rule, as its disclosed row names it."""
KEPT = "adjusted_precision_kept"
"""Stored adjusted closes the rule's precision kept, as their disclosed row names them."""
FULL_HISTORY = "FULL_HISTORY_AUDIT"
"""The Goal entry of the rule's decision on a full-history audit, never a membership change."""
ADJUSTED_PRECISION = "ADJUSTED_PRECISION_KEPT"
"""The Goal entry recording listings whose stored adjusted closes stood under the precision."""
OBSERVATIONS_KEPT = "OBSERVATIONS_KEPT"
"""The Goal entry naming the observation rows and blocks an update kept as stored."""
PANEL_CELLS = "panel_cells_kept"
"""Stored Feature values kept in place of recomputed ones, as their disclosed row names them."""
PANEL_KEPT = "PANEL_CELLS_KEPT"
"""The Goal entry naming the count and agreement of Panel cells kept outside rewritten spans."""


def rule_actor_id(rule_hash: str) -> str:
    """The actor identifier a Host rule signs with."""
    return f"host-rule:{blake3_hex(rule_hash)[:16]}"


def rule_receipt(saved: Mapping[str, Any]) -> tuple[str, str] | None:
    """The option and rule hash of an applied choice a Host rule signed, else None."""
    receipt = saved.get("receipt")
    effect = saved.get("effect") or {}
    if not receipt or not effect or effect.get("failure_reasons"):
        return None
    actor, proposal = receipt["actor_submission"], receipt["submission"]["proposal"]
    rule = proposal["rationale"].partition("; rule:")[2]
    signed = (
        actor["actor_kind"] == "HOST_FALLBACK"
        and is_blake3(rule)
        and actor.get("actor_id") == rule_actor_id(rule)
    )
    return (proposal["option_id"], rule) if signed else None


@dataclasses.dataclass(frozen=True, slots=True)
class Held:
    """The option a rule holds for one anomaly, and the case and session it first took it in."""

    option: str
    case_token: str
    session: str


def held_decisions(
    choices: Iterable[tuple[Any, Mapping[str, Any]]],
    rule_hash: str,
    quarantined: Collection[str] = (),
) -> dict[tuple[str, str | None], Held]:
    """Each (listing, anomaly signature) whose newest decision is this rule's, with its option.

    The decisions read oldest first: a later one on the same anomaly by anyone else (the
    person's choice) ends the rule's hold, and a quarantine since released holds nothing.
    """
    held: dict[tuple[str, str | None], Held] = {}
    for document, saved in choices:
        signed = rule_receipt(saved)
        case = FeatureInputAgentCase.read_document(document)
        for item in case.evidence:
            if item.listing_id not in case.listing_ids or not item.anomaly_signature_hash:
                continue
            key = (item.listing_id, item.anomaly_signature_hash)
            before = held.pop(key, None)
            if signed is not None and signed[1] == rule_hash:
                held[key] = (
                    before
                    if before is not None and before.option == signed[0]
                    else Held(signed[0], case.case_token, item.range_end.isoformat())
                )
    return {
        key: one for key, one in held.items() if one.option != QUARANTINE or key[0] in quarantined
    }


def choice_in_waiting(
    choices: Iterable[tuple[Any, Mapping[str, Any]]],
    case: FeatureInputAgentCase,
    policy_hash: str,
    *,
    waiting: Collection[str],
) -> tuple[FeatureInputAgentCase, Mapping[str, Any]] | None:
    """The case and the saved choice to set these companies aside for the same prices, made on an
    earlier day whose update never ran again to put it into effect; None where the newest choice on
    them has had its effect, was the rule's own, was made on another list or under another policy,
    or where its case was cleared or replaced since: the prices were good on a day between.

    Args:
        choices: Every saved choice with its case, oldest first.
        case: The day's own case.
        policy_hash: The policy a choice is executed under now.
        waiting: The documents of the cases of the day's own list whose choice still waits.
    """
    if not case.prices:
        return None
    newest, own = None, ""
    for document, saved in choices:
        earlier = FeatureInputAgentCase.read_document(document)
        if earlier.prices == case.prices:
            newest, own = (earlier, saved), document
    if newest is None or newest[1].get("effect") or not (receipt := newest[1].get("receipt")):
        return None
    stands = (
        sets_aside_by_choice(receipt)
        and receipt["execution_policy_hash"] == policy_hash
        and own in waiting
    )
    return newest if stands else None


Segments = tuple[tuple[str, str, float], ...]
"""A back-adjustment's segments: first session, last session and factor."""
Rebases = tuple[tuple[str, str, str, float, float, str], ...]
"""A split's rebases of the raw bars: ex-date, the first and last session rebased, the price and
volume factors and the rebase's receipt."""
KeptObservations = tuple[
    str, tuple[tuple[str, str, int, float], ...], tuple[int, ...], tuple[float, float]
]
"""An update's observations kept as stored: its frozen snapshot, each rebased listing's rows
whose recomputed values differed within the agreement (listing, rebase receipt, rows, largest
relative difference), the frozen blocks kept and the agreement."""
KeptListing = tuple[str, str, float, Segments, Rebases]
"""A listing whose closes stood: its id, the rule's hash, the largest difference, its adjusted
segments and its raw rebases."""

KeptPanel = tuple[str, str, int]
"""A listing whose stored Feature values stood: its id, the rule's hash and how many."""


_REBASE_KEYS = (
    "ex_date", "first_session", "last_session", "price_factor", "volume_factor", "receipt_hash"
)  # fmt: skip
"""A change document's rebase disclosure, in the order the Goal keeps it."""


def _segments(parts: Iterable[Sequence[Any]]) -> Segments:
    return tuple((str(first), str(last), float(factor)) for first, last, factor in parts)


def _rebases(items: Iterable[Sequence[Any]]) -> Rebases:
    return tuple(
        (str(ex), str(first), str(last), float(price), float(volume), str(receipt))
        for ex, first, last, price, volume, receipt in items
    )


def kept_listings(
    entries: Iterable[Mapping[str, Any]],
) -> dict[str, tuple[str, float, Segments, Rebases]]:
    """Each listing whose stored adjusted closes stood under the rule's precision, latest first.

    With the largest difference kept and a back-adjustment's segments (none when they stood).
    A listing's rebases gather across its entries, each once, so a later keep never hides one.
    """
    stood: dict[str, tuple[str, float, Segments, Rebases]] = {}
    for e in entries:
        if e.get("operation") == ADJUSTED_PRECISION and e.get("decided_by") == "RULE":
            listings, largest = e["listing_ids"], e["largest_relative_differences"]
            segments = e.get(ADJUSTMENT_SEGMENTS) or [()] * len(listings)
            rebases = e.get(RAW_REBASES) or [()] * len(listings)
            for listing, kept, parts, raw in zip(listings, largest, segments, rebases, strict=True):
                earlier = stood[str(listing)][3] if str(listing) in stood else ()
                gathered = earlier + tuple(r for r in _rebases(raw) if r not in earlier)
                stood[str(listing)] = (str(e["rule_hash"]), float(kept), _segments(parts), gathered)
    return stood


def kept_observations(entries: Iterable[Mapping[str, Any]]) -> tuple[KeptObservations, ...]:
    """Each update snapshot's observations kept as stored under the rule, once a snapshot."""
    found = {
        str(e["observation_snapshot_hash"]): (
            str(e["observation_snapshot_hash"]),
            tuple((str(a), str(b), int(n), float(x)) for a, b, n, x in e["kept_rows"]),
            tuple(int(block) for block in e["kept_blocks"]),
            (float(e["rebase_agreement"][0]), float(e["rebase_agreement"][1])),
        )
        for e in entries
        if e.get("operation") == OBSERVATIONS_KEPT and e.get("decided_by") == "RULE"
    }
    return tuple(found[key] for key in sorted(found))


def kept_panel(entries: Iterable[Mapping[str, Any]]) -> tuple[KeptPanel, ...]:
    """Each listing's stored Feature values kept in place of recomputed ones, latest first."""
    found = {
        str(e["listing_id"]): (str(e["listing_id"]), str(e["rule_hash"]), int(e["kept_cells"]))
        for e in entries
        if e.get("operation") == PANEL_KEPT and e.get("decided_by") == "RULE"
    }
    return tuple(found[key] for key in sorted(found))


def approved_audits(entries: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The rule's audit approvals among these entries, less any its cycle did not admit."""
    last: dict[Any, Mapping[str, Any]] = {}
    for e in entries:  # oldest first: a retried audit's later status stands
        if e.get("operation") == FULL_HISTORY and e.get("decided_by") == "RULE":
            last[e.get("audit_id")] = e
    return [e for e in last.values() if e.get("status") == "DECIDED_BY_RULE"]


def attach(
    decide: Any,
    holds: Callable[[Any, Any], bool],
    rule: DataDecisionRule,
    authority: Authority,
    entries: Callable[[], Iterable[Mapping[str, Any]]],
    record: Callable[[dict[str, Any]], None],
    task: str,
) -> Callable[..., Any]:
    """Give a Task's decide its holds, audits, precision and records of what the rule kept.

    The records name the closes that stood and the observations an update kept as stored.
    """

    def panel_kept(listing_id: str, count: int) -> None:
        """Disclose the cells kept outside rewritten spans, under the rule's live authority."""
        with authority() as held:
            if held is not None and count:
                record({
                    "operation": PANEL_KEPT, "status": "KEPT_BY_RULE", "decided_by": "RULE",
                    "listing_id": listing_id, "kept_cells": count,
                    "panel_agreement": list(rule.panel_agreement),
                    "rule_hash": rule.rule_hash, **held,
                })  # fmt: skip

    granted: list[Any] = []
    decide.holds = holds
    decide.audit = partial(audit, rule, authority, entries, record, task)
    decide.precision = partial(precision, rule, authority, granted)
    decide.agreement = partial(agreement, rule, authority)
    decide.panel_agreement = partial(agreement, rule, authority, panel=True)
    decide.panel_kept = panel_kept
    decide.kept = partial(kept, rule, granted, record)
    decide.retained = partial(retained, rule, authority, record)
    return cast(Callable[..., Any], decide)


def precision(rule: DataDecisionRule, authority: Authority, granted: list[Any]) -> float:
    """The precision a maintenance cycle may keep stored closes under.

    The rule's while its authority holds, which then records the cycle's keeps; else none, and
    the series restates.
    """
    with authority() as held:
        granted[:] = [] if held is None else [held]
    return rule.adjusted_precision if granted else 0.0


def agreement(
    rule: DataDecisionRule, authority: Authority, *, panel: bool = False
) -> tuple[float, float]:
    """The live rule's Feature or Panel agreement; no authority keeps no numerical gap."""
    bound = rule.panel_agreement if panel else rule.rebase_agreement
    with authority() as held:
        return bound if held is not None else (0.0, 0.0)


def kept(
    rule: DataDecisionRule,
    granted: list[Any],
    record: Callable[[dict[str, Any]], None],
    documents: Iterable[Mapping[str, Any]],
    manifest_listings: Iterable[Any],
) -> None:
    """Record the listings whose stored adjusted closes stood under the rule's precision.

    Each carries its symbol, the largest relative difference the provider sent again and a
    back-adjustment's segments (none when the closes stood as stored), as its maintenance change
    document records them.
    """
    symbols = {item.listing_id: item.symbol for item in manifest_listings}
    listings = {
        str(item["listing_id"]): (
            symbols.get(str(item["listing_id"]), str(item["listing_id"])),
            float(item["adjusted_precision_kept"]),
            _segments(item.get(ADJUSTMENT_SEGMENTS, ())),
            _rebases([r[k] for k in _REBASE_KEYS] for r in item.get(RAW_REBASES, ())),
        )
        for item in documents
        if "adjusted_precision_kept" in item
    }
    if not listings:
        return
    if not granted:  # a keep needs a precision, which only a live authority grants
        raise ValueError("workspace_maintenance.precision_kept_without_authority")
    held, ordered = granted[0], sorted(listings)
    record(
        {
            "operation": ADJUSTED_PRECISION,
            "decided_by": "RULE",
            "status": "KEPT_BY_RULE",
            "listing_ids": ordered,
            "symbols": [listings[item][0] for item in ordered],
            "largest_relative_differences": [listings[item][1] for item in ordered],
            ADJUSTMENT_SEGMENTS: [listings[item][2] for item in ordered],
            RAW_REBASES: [listings[item][3] for item in ordered],
            "adjusted_precision": rule.adjusted_precision,
            "rebase_agreement": list(rule.rebase_agreement),
            "rule_hash": rule.rule_hash,
            **held,
        }
    )


def retained(
    rule: DataDecisionRule,
    authority: Authority,
    record: Callable[[dict[str, Any]], None],
    snapshot: Any,
) -> None:
    """Record under the live authority the observations an update's frozen snapshot kept.

    Each rebased listing's rows whose recomputed values differed within the rule's agreement,
    with the largest difference, and the frozen blocks kept so; nothing when it kept none.
    """
    rows = [
        [item.listing_id, item.receipt_hash, item.kept_within, item.kept_largest]
        for item in snapshot.rebases
        if item.kept_within
    ]
    if not (rows or snapshot.kept_blocks):
        return
    with authority() as held:
        if held is None:
            return
        record(
            {
                "operation": OBSERVATIONS_KEPT,
                "decided_by": "RULE",
                "status": "KEPT_BY_RULE",
                "observation_snapshot_hash": snapshot.snapshot_hash,
                "kept_rows": rows,
                "kept_blocks": list(snapshot.kept_blocks),
                "rebase_agreement": list(snapshot.kept_agreement or rule.rebase_agreement),
                "rule_hash": rule.rule_hash,
                **held,
            }
        )


def audit(
    rule: DataDecisionRule,
    authority: Authority,
    entries: Callable[[], Iterable[Mapping[str, Any]]],
    record: Callable[[dict[str, Any]], None],
    task: str,
    listings: Mapping[str, str],
) -> bool:
    """Record the listings whose whole history this Task's update read under the rule.

    Args:
        rule: The workspace's declared rule, or the shipped default.
        authority: The Task's authority, held while the record is written.
        entries: The entries the Task's ledger holds.
        record: Writes one decision into that ledger.
        task: The Task whose cycle read them.
        listings: The listings whose source changed what was stored, with their symbols.

    Returns:
        Whether any was new to the ledger and recorded; without its authority none is.
    """
    own = [
        e for e in entries() if e.get("task_id") == task and e.get("rule_hash") == rule.rule_hash
    ]
    new = sorted(set(listings) - {item for e in approved_audits(own) for item in e["listing_ids"]})
    if not new:
        return False
    with authority() as held:
        if held is None:
            return False
        record(
            {
                "operation": FULL_HISTORY,
                "decided_by": "RULE",
                "status": "DECIDED_BY_RULE",
                "listing_ids": new,
                "symbols": [listings[item] for item in new],
                "rule_hash": rule.rule_hash,
                **held,
                "audit_id": canonical_hash([task, new, rule.rule_hash]),
            }
        )
    return True


def same_day(
    old: Any, new: Any, members: Callable[[Any], Collection[str]], set_aside: Collection[str]
) -> bool:
    """Whether a day's new plan is its earlier one again, but for the listings the rule set aside.

    Args:
        old: The sealed plan of the day that stopped, with its own data plan.
        new: The plan made since.
        members: The listings a data plan's membership holds.
        set_aside: The listings the rule quarantined under the stopped day.

    Returns:
        True when both plans name the same day of the same book under the same owners and the
        new one's members are the old one's without exactly these listings.
    """
    same = {"content_hash", "checkpoint_hash", "data_plan"}
    if old.model_dump(exclude=same) != new.model_dump(exclude=same):
        return False
    clocks = {"membership_revision", "request_hash", "knowledge_cutoff_at", "requested_at"}
    data = {"content_hash": True, "before": True, "request": clocks}
    if old.data_plan.model_dump(exclude=data) != new.data_plan.model_dump(exclude=data):
        return False
    before, after = set(members(old.data_plan)), set(members(new.data_plan))
    return after < before and before - after == set(set_aside)
